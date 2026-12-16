import json
from scenarios import CASES,run
from contract import Deal,Terms,make_event
from decimal import Decimal as D
allcases=[]
for name,kw,expected in CASES:
 d=Deal(Terms(deal_id=name,advance_pct=D(kw.get('advance','0')))); states=[]
 def snap():
  states.append(dict(state=d.state,reserve=d.reserve,paid=d.paid_seller,refund=d.refunded_buyer,act=d.act,quality=d.quality,journal=list(d.journal)))
 def send(k,s,t,data,signed=True):
  d.apply(make_event(str(len(states)),name,k,s,t,data,signed));snap()
 snap()
 if not kw.get('fund',True): d.tick('2026-12-21T09:00');snap()
 else:
  send('RESERVE','bank','2026-12-18T12:00',{'amount':d.required_reserve()});send('SHIP','seller','2026-12-21T08:00',{'sdiz':'DEMO','weight_t':'100'});send('ACCEPTANCE','elevator','2026-12-21T15:00',{'weight_t':kw.get('weight','100')});send('QUALITY','lab','2026-12-21T17:00',{'moisture':kw.get('moisture','14.0'),'weed':'2.0'},kw.get('lab_signed',True))
  if not kw.get('lab_signed',True):send('QUALITY','lab','2026-12-21T17:01',{'moisture':'14.0','weed':'2.0'})
 allcases.append(states)
open('data.js','w').write('const cases = '+json.dumps(allcases,ensure_ascii=False)+';')
