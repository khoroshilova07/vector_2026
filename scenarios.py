import json
from decimal import Decimal as D
from contract import Deal, Terms, make_event

def run(name, weight="100", moisture="14.0", weed="2.0", fund=True, lab_signed=True, advance="0"):
    deal = Deal(Terms(deal_id=name, advance_pct=D(advance)))
    n = [0]
    def send(kind, sender, at, data, signed=True):
        n[0] += 1
        return deal.apply(make_event(f"{name}-{n[0]}", name, kind, sender, at, data, signed))
    if not fund:
        deal.tick("2026-12-21T09:00")
        send("SHIP", "seller", "2026-12-21T10:00", {"sdiz": "DEMO"})
        return deal
    send("RESERVE", "bank", "2026-12-18T12:00", {"amount": deal.required_reserve()})
    send("SHIP", "seller", "2026-12-21T08:00", {"sdiz": "DEMO", "weight_t": "100"})
    send("ACCEPTANCE", "elevator", "2026-12-21T15:00", {"weight_t": weight})
    send("QUALITY", "lab", "2026-12-21T17:00", {"moisture": moisture, "weed": weed}, lab_signed)
    return deal

CASES = [  # имя, аргументы, ожидаемые: состояние, продавцу, покупателю, в резерве (копейки)
    ("S1-norma", {}, ("PAID", 101850000, 1527750, 0)),
    ("S2-vlazhnost", {"moisture": "16.0"}, ("PAID", 99813000, 3564750, 0)),
    ("S3-ves", {"weight": "97"}, ("DISPUTE", 0, 0, 103377750)),
    ("S4-bez-podpisi", {"lab_signed": False}, ("SHIPPED", 0, 0, 103377750)),
    ("S5-net-rezerva", {"fund": False}, ("CANCELLED", 0, 0, 0)),
    ("S6-avans", {"advance": "30", "moisture": "16.0"}, ("PAID", 99813000, 3564750, 0)),
]

if __name__ == "__main__":
    out, ok_all = [], True
    for name, kw, expected in CASES:
        d = run(name, **kw)
        got = (d.state, d.paid_seller, d.refunded_buyer, d.reserve)
        ok = got == expected; ok_all &= ok
        print(f"{'OK ' if ok else 'FAIL'} {name:16} {d.state:9} продавцу={got[1]/100:>12.2f} покупателю={got[2]/100:>10.2f} резерв={got[3]/100:>12.2f}")
        out.append(dict(scenario=name, state=d.state, paid_seller_rub=got[1]/100, refunded_buyer_rub=got[2]/100,
                        reserve_rub=got[3]/100, passed=ok, journal=d.journal))
    json.dump(out, open("results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("Все сценарии пройдены" if ok_all else "ЕСТЬ ОШИБКИ")
    raise SystemExit(0 if ok_all else 1)
