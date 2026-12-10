"""OKX v2.3-P research-only preview. Reads existing scanner.py; never places orders."""
import json,os,time,urllib.parse,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from scanner import COINS,fetch,trend4,patterns

EQUITY=float(os.getenv('RESEARCH_EQUITY_USDT','350'))
RISK_PCT=float(os.getenv('RESEARCH_RISK_PCT','0.5'))
FEE_BPS=float(os.getenv('RESEARCH_FEE_BPS','5'))
SLIP_BPS=float(os.getenv('RESEARCH_SLIP_BPS','2'))
MIN_NET_RR=float(os.getenv('RESEARCH_MIN_NET_RR','2'))
MAX_AGE_MIN=float(os.getenv('RESEARCH_MAX_AGE_MIN','90'))
assert 0<EQUITY<=1e8 and 0<RISK_PCT<=1 and 0<=FEE_BPS<=100 and 0<=SLIP_BPS<=100 and 1<=MIN_NET_RR<=5

# The output is explicitly not an executable OKX contract quantity.
def preview(side,entry,stop,equity=EQUITY,risk_pct=RISK_PCT,fee_bps=FEE_BPS,slip_bps=SLIP_BPS,min_rr=MIN_NET_RR):
    sign=1 if side=='LONG' else -1
    risk=sign*(entry-stop)
    if entry<=0 or stop<=0 or risk<=0:return {'status':'INVALID_STOP'}
    budget=equity*risk_pct/100
    # Conservative round-trip fee+slippage estimate in quote currency per base unit.
    rate=(fee_bps+slip_bps)/10000
    unit_loss=risk+rate*(entry+stop)
    if unit_loss<=0:return {'status':'INVALID_RISK'}
    qty=budget/unit_loss
    # Solve net reward / net loss >= min_rr using a target-side cost approximation.
    # net gain = qty * [sign*(tp-entry)-rate*(entry+tp)]
    # required net gain per base unit = min_rr*unit_loss.
    denom=sign-rate
    numerator=min_rr*unit_loss+rate*entry
    if abs(denom)<1e-9:return {'status':'INVALID_COST'}
    tp=(numerator+sign*entry)/denom
    if tp<=0 or sign*(tp-entry)<=0:return {'status':'INVALID_TARGET'}
    net_reward=sign*(tp-entry)-rate*(entry+tp)
    net_rr=net_reward/unit_loss
    return {'status':'RESEARCH_ONLY','entry_reference':entry,'stop_reference':stop,
            'tp_reference':tp,'gross_rr':sign*(tp-entry)/risk,
            'net_rr_estimate':net_rr,'risk_budget_usdt':budget,
            'base_units_estimate':qty,'notional_usdt_estimate':qty*entry,
            'assumed_fee_bps_per_side':fee_bps,'assumed_slippage_bps_per_side':slip_bps,
            'notes':'Indicative base-asset units, NOT OKX contract count. Next-candle fill, spread, funding, tick/lot and liquidation unverified.'}

def evaluate(coin,now):
    h1=fetch(coin,'1H');h4=fetch(coin,'4H')
    # fetch() is expected to return ONLY completed candles.
    last=h1[-1];close_ms=last['ts']+3600000
    age=(now-close_ms)/60000
    if age<0 or age>MAX_AGE_MIN:return {'coin':coin,'status':'STALE_REVIEW_ONLY','age_min':round(age,1)}
    # Only 4H candles fully closed at 1H signal close may affect trend.
    eligible=[x for x in h4 if x['ts']+14400000<=close_ms]
    if len(eligible)<60:return {'coin':coin,'status':'INSUFFICIENT_4H'}
    trend=trend4(eligible)
    found,*_=patterns(h1,trend)
    candidates=[]
    for x in found:
        side=x['side'];entry=last['c']
        stop=last['l'] if side=='LONG' else last['h']
        p=preview(side,entry,stop)
        candidates.append({'pattern':x['pattern'],'side':side,'score':x['score'],**p})
    return {'coin':coin,'status':'WATCH_RESEARCH' if candidates else 'WAIT','trend4':trend,
            'signal_close_utc':datetime.fromtimestamp(close_ms/1000,timezone.utc).isoformat(),
            'age_min':round(age,1),'candidates':candidates}

def send_telegram(message):
    token=os.getenv('TELEGRAM_BOT_TOKEN');chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:return 'SKIPPED_NO_SECRETS'
    payload=urllib.parse.urlencode({'chat_id':chat,'text':message}).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=payload)
    with urllib.request.urlopen(req,timeout=20) as response:
        result=json.load(response)
    if not result.get('ok'):raise RuntimeError('Telegram rejected message')
    return 'SENT'

def main():
    now=int(time.time()*1000);rows=[];errors=[]
    for coin in COINS:
        try:rows.append(evaluate(coin,now))
        except Exception as ex:errors.append(f'{coin}: {type(ex).__name__}: {ex}')
    if not rows:raise RuntimeError('No valid coin data')
    report={'version':'2.3-P','generated_utc':datetime.now(timezone.utc).isoformat(),
            'mode':'RESEARCH_ONLY_NO_ORDERS','risk_equity_usdt':EQUITY,
            'risk_pct':RISK_PCT,'rows':rows,'errors':errors,
            'disclaimer':'Signal candle close is NOT a confirmed next-bar fill. Quantity is base units, not OKX contracts. Fees/slippage hypothetical; funding, liquidation, spread and order book not included.'}
    Path('scanner_preview_v2_3_p_report.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['OKX v2.3-P | RESEARCH ONLY | NO ORDERS']
    for row in rows:
        lines.append(f"{row['coin']} {row['status']} | 4H {row.get('trend4','?')}")
        for c in row.get('candidates',[])[:2]:
            if c['status']=='RESEARCH_ONLY':
                lines.append(f"  {c['pattern']} {c['side']} | Entry ref {c['entry_reference']:.8g} | SL ref {c['stop_reference']:.8g} | TP ref {c['tp_reference']:.8g} | net RR est {c['net_rr_estimate']:.2f} | base qty est {c['base_units_estimate']:.6g}")
            else:lines.append(f"  {c['pattern']} {c['side']} | {c['status']}")
    lines.append('Assumptions: fee 5bps/side, slip 2bps/side. Funding/fills NOT verified. Not a trade signal.')
    if errors:lines.append('Data errors: '+str(len(errors)))
    message='\n'.join(lines)
    print(message)
    if os.getenv('SEND_RESEARCH_TELEGRAM','false').lower()=='true':print('Telegram:',send_telegram(message))
    if errors:raise RuntimeError('Partial data errors; inspect JSON')
if __name__=='__main__':main()
