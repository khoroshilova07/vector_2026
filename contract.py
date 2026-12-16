"""Смарт-контракт поставки одной партии пшеницы (симуляция).
Деньги считаются в копейках (int). Подписи: HMAC-SHA256 ключом участника из справочника."""
import hashlib, hmac, json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal as D, ROUND_HALF_UP

KEYS = {r: f"demo-key-{r}".encode() for r in ("seller", "buyer", "elevator", "lab", "bank")}

@dataclass(frozen=True)
class Terms:                                  # параметры договора
    deal_id: str
    weight_t: D = D("100")
    price_per_t: int = 1_018_500              # 10 185 руб./т в копейках
    funding_deadline: str = "2026-12-20T18:00"
    base_moisture: D = D("14.0")              # ГОСТ 9353-2016
    base_weed: D = D("2.0")                   # ГОСТ 9353-2016 (1-4 классы)
    # Всё ниже: демонстрационные значения, согласуются сторонами
    discount_per_pp: D = D("1.0")             # % цены за 1 п.п. выше базиса
    bonus_per_pp: D = D("0.5")                # % цены за 1 п.п. ниже базиса
    bonus_floor_moisture: D = D("12.0")
    bonus_floor_weed: D = D("1.0")
    max_moisture: D = D("17.0")               # выше: ручное рассмотрение
    max_weed: D = D("5.0")                    # выше: ручное рассмотрение
    weight_tolerance_pct: D = D("0.5")
    advance_pct: D = D("0")                   # задание со звёздочкой

def kop(x): return int(x.quantize(D("1"), ROUND_HALF_UP))

def canonical(e): return json.dumps({k: e[k] for k in e if k != "signature"}, sort_keys=True, ensure_ascii=False).encode()

def make_event(event_id, deal_id, kind, sender, at, data, signed=True):
    e = dict(id=event_id, deal_id=deal_id, kind=kind, sender=sender, at=at, data=data)
    if signed:
        e["signature"] = hmac.new(KEYS[sender], canonical(e), hashlib.sha256).hexdigest()
    return e

def signature_ok(e):
    key = KEYS.get(e.get("sender"))
    return bool(key and e.get("signature")) and hmac.compare_digest(
        e["signature"], hmac.new(key, canonical(e), hashlib.sha256).hexdigest())

SENDER = {"RESERVE": "bank", "SHIP": "seller", "ACCEPTANCE": "elevator", "QUALITY": "lab",
          "RESOLVE_BUYER": "buyer", "RESOLVE_SELLER": "seller"}
ALLOWED = {"RESERVE": {"AGREED"}, "SHIP": {"FUNDED"}, "ACCEPTANCE": {"SHIPPED"}, "QUALITY": {"SHIPPED"},
           "RESOLVE_BUYER": {"DISPUTE"}, "RESOLVE_SELLER": {"DISPUTE"}}

@dataclass
class Deal:
    terms: Terms
    state: str = "AGREED"
    reserve: int = 0
    paid_seller: int = 0
    refunded_buyer: int = 0
    act: dict = None
    quality: dict = None
    resolutions: dict = field(default_factory=dict)
    seen: set = field(default_factory=set)
    journal: list = field(default_factory=list)

    def log(self, at, what, note, before=None):
        self.journal.append(dict(at=at, event=what, before=before or self.state, after=self.state,
                                 note=note, reserve=self.reserve))

    def required_reserve(self):
        """Цена партии плюс максимально возможная надбавка."""
        t = self.terms
        top = (t.base_moisture - t.bonus_floor_moisture + t.base_weed - t.bonus_floor_weed) * t.bonus_per_pp
        return kop(t.weight_t * t.price_per_t * (1 + top / 100))

    def price(self, weight, moisture, weed):
        t = self.terms
        adj = D(0)
        for value, base, floor in ((moisture, t.base_moisture, t.bonus_floor_moisture),
                                   (weed, t.base_weed, t.bonus_floor_weed)):
            if value > base:
                adj -= (value - base) * t.discount_per_pp
            else:
                adj += (base - max(value, floor)) * t.bonus_per_pp
        billable = min(weight, t.weight_t)
        return kop(billable * t.price_per_t * (1 + adj / 100)), adj

    def tick(self, now):
        if self.state == "AGREED" and datetime.fromisoformat(now) > datetime.fromisoformat(self.terms.funding_deadline):
            self.state = "CANCELLED"
            self.log(now, "DEADLINE", "резерв не поступил к сроку, отмена до отгрузки", "AGREED")

    def apply(self, e):
        self.tick(e["at"])
        reason = None
        if not signature_ok(e): reason = "нет подписи или подпись неверна"
        elif e["deal_id"] != self.terms.deal_id: reason = "событие другой сделки"
        elif e["id"] in self.seen: reason = "повторное событие"
        elif SENDER.get(e["kind"]) != e["sender"]: reason = "отправитель не уполномочен"
        elif self.state not in ALLOWED[e["kind"]]: reason = f"недопустимо в состоянии {self.state}"
        elif e["kind"] == "RESERVE" and e["data"]["amount"] != self.required_reserve(): reason = "неверная сумма резерва"
        elif (e["kind"] == "ACCEPTANCE" and self.act) or (e["kind"] == "QUALITY" and self.quality): reason = "документ уже получен"
        if reason:
            self.log(e["at"], e["kind"], "ОТКЛОНЕНО: " + reason)
            return False
        self.seen.add(e["id"])
        before, d, note = self.state, e["data"], "принято"
        if e["kind"] == "RESERVE":
            self.reserve, self.state = d["amount"], "FUNDED"
        elif e["kind"] == "SHIP":
            self.state = "SHIPPED"
            adv = kop(self.terms.weight_t * self.terms.price_per_t * self.terms.advance_pct / 100)
            if adv:
                self.reserve -= adv; self.paid_seller += adv
                note = f"отгрузка, аванс {adv/100:.2f} руб."
        elif e["kind"] == "ACCEPTANCE":
            self.act, note = d, f"вес {d['weight_t']} т"
        elif e["kind"] == "QUALITY":
            self.quality, note = d, f"влажность {d['moisture']}%, сорная {d['weed']}%"
        else:
            self.resolutions[e["sender"]] = d
            note = "решение стороны получено"
        self.log(e["at"], e["kind"], note, before)
        if self.state == "SHIPPED" and self.act and self.quality:
            self._evaluate(e["at"])
        elif self.state == "DISPUTE" and len(self.resolutions) == 2:
            self._resolve(e["at"])
        return True

    def _evaluate(self, at):
        t = self.terms
        w, m, s = D(self.act["weight_t"]), D(self.quality["moisture"]), D(self.quality["weed"])
        problems = []
        if abs(w - t.weight_t) / t.weight_t * 100 > t.weight_tolerance_pct: problems.append("вес вне допуска")
        if m > t.max_moisture: problems.append("влажность вне допуска")
        if s > t.max_weed: problems.append("сорная примесь вне допуска")
        if problems:
            self.state = "DISPUTE"
            self.log(at, "CHECK", ", ".join(problems) + "; деньги остаются в резерве", "SHIPPED")
            return
        total, adj = self.price(w, m, s)
        self.state = "ACCEPTED"
        self.log(at, "CHECK", f"корректировка {adj:+f}%, итоговая цена {total/100:.2f} руб.", "SHIPPED")
        self._pay(at, total)

    def _pay(self, at, total):
        due = total - self.paid_seller
        refund = self.reserve - due
        assert 0 <= due and 0 <= refund
        self.paid_seller += due; self.refunded_buyer += refund; self.reserve = 0
        self.state = "PAID"
        self.log(at, "PAYMENT", f"продавцу {due/100:.2f}, возврат покупателю {refund/100:.2f} руб.", "ACCEPTED")

    def _resolve(self, at):
        a, b = self.resolutions["buyer"], self.resolutions["seller"]
        if a != b:
            self.log(at, "RESOLUTION", "решения сторон расходятся, спор продолжается")
            self.resolutions.clear(); return
        if a["action"] == "accept" and self.paid_seller <= a["total"] <= self.paid_seller + self.reserve:
            self.state = "ACCEPTED"
            self.log(at, "RESOLUTION", "согласованная цена", "DISPUTE")
            self._pay(at, a["total"])
        elif a["action"] == "cancel":
            self.refunded_buyer += self.reserve; self.reserve = 0; self.state = "CANCELLED"
            self.log(at, "RESOLUTION", f"отмена; остаток резерва возвращён; аванс к возврату по договору: {self.paid_seller/100:.2f}", "DISPUTE")
        else:
            self.log(at, "RESOLUTION", "некорректное решение, спор продолжается")
            self.resolutions.clear()
