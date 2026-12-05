"""Random hostile requests: anything but a typed EngineError is a bug."""
import random, collections, traceback, json, calendar
from datetime import date, timedelta
from bondengine import service, io
from bondengine.errors import EngineError
from pathlib import Path
cal=io.load_calendar(Path("data/holidays.json")); curve=io.load_curve(Path("data/curve.json"))
rng=random.Random(99); found={}
def me(y,m): return date(y,m,calendar.monthrange(y,m)[1])
def rdate():
    r=rng.random()
    if r<0.4: return me(rng.randint(2024,2040),rng.randint(1,12))-timedelta(days=rng.choice([0,0,1,2]))
    if r<0.45: return rng.choice([date(1,1,1),date(1,3,1),date(9999,12,31),date(1900,1,1)])
    return date(2024,1,1)+timedelta(days=rng.randint(0,6000))
WEIRD=[0,-1,1,1.5,1e308,-1e308,10**400,10**30,"abc","1",None,True,[],{},[1],"1e400",1e-300]
DC=["30/360","30/360-US","30E/360","30E/360-ISDA","ACT/360","ACT/365F","ACT/ACT-ISDA","ACT/ACT-ICMA"]
def run(fn,body):
    try: out=fn(body); json.dumps(out,allow_nan=False)
    except EngineError: pass
    except Exception as e:
        tb=traceback.extract_tb(e.__traceback__)[-1]
        found.setdefault((type(e).__name__,tb.name,tb.line),body)
for i in range(30000):
    a,b=sorted([rdate(),rdate()])
    s=a+timedelta(days=rng.choice([0,1,rng.randint(0,max(0,(b-a).days))])) if a<date(9000,1,1) else a
    s=min(max(s,date(1,1,5)),date(9999,12,1))
    if rng.random()<0.3 and 1<b.year<9999: s=b-timedelta(days=rng.randint(1,4))
    bond={"isin":"F","issue_date":a.isoformat(),"maturity_date":b.isoformat(),"coupon_rate":rng.choice([0,0.07,1]),
          "frequency":rng.choice([1,2,4,12]),"day_count":rng.choice(DC),"ex_coupon_days":rng.choice([0,0,7,30])}
    body={"bond":bond,"settlement":s.isoformat()}
    if rng.random()<0.5: body["yield"]=rng.choice([0.07,-0.95,10,0])
    else: body["clean_price"]=rng.choice([100,1,1e-9,1e6,50])
    if rng.random()<0.15: body[rng.choice(["quantity","yield","clean_price","settlement"])]=rng.choice(WEIRD)
    if rng.random()<0.1: bond[rng.choice(list(bond)+["face_value","first_coupon_date","step_coupons"])]=rng.choice(WEIRD)
    run(lambda x: service.price_request(x,cal,curve),body)
for i in range(1500):
    run(service.elasticity_request,{"prices":[rng.choice([99,100,101,1e-300,1e300]+WEIRD) if rng.random()<0.15 else 99+rng.random()*2 for _ in range(rng.randint(0,6))],
        "quantities":[rng.choice([1,10,100,1e300]) for _ in range(rng.randint(0,6))],"target_quantity":rng.choice([None,5,1e-300,1e300,-1,"x"])})
    run(service.book_request,{"orders":[{"order_id":str(j),"price":rng.choice([99,100]+WEIRD[:4]),"lots":rng.choice([1,5]+WEIRD)} for j in range(rng.randint(0,3))],
        "issue_lots":rng.choice([1,10]+WEIRD),"reserve_price":rng.choice([0,99,"x",1e400])})
print(len(found),"distinct crash sites")
for k,v in found.items(): print("\n",k,"\n   ",str(v)[:330])
raise SystemExit(1 if found else 0)
