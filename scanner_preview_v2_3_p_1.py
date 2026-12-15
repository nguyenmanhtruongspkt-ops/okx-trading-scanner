"""v2.3-P.1 structural feasibility preview; imports unchanged scanner.py. No orders."""
import json,os,time,urllib.parse,urllib.request
from pathlib import Path
from datetime import datetime,timezone
from scanner import COINS,fetch,trend4,patterns

EQUITY=350.0;RISK_PCT=.5;FEE_BPS=5.;SLIP_BPS=2.;MIN_ATR=.5;MAX_COST_R=.25;MIN_NET_RR=1.5;MAX_AGE_MIN=90

def atr(rows,n=14):
    if len(rows)<n+1:return None
    return sum(max(x['h']-x['l'],abs(x['h']-rows[i-1]['c']),abs(x['l']-rows[i-1]['c'])) for i,x in enumerate(rows) if i>=len(rows)-n)/n

def swings(rows):
    highs=[];lows=[]
    for i in range(2,len(rows)-2):
        w=rows[i-2:i+3]
        if rows[i]['h']==max(x['h'] for x in w) and sum(x['h']==rows[i]['h'] for x in w)==1:highs.append(rows[i]['h'])
        if rows[i]['l']==min(x['l'] for x in w) and sum(x['l']==rows[i]['l'] for x in w)==1:lows.append(rows[i]['l'])
    return highs,lows

def evaluate_candidate(side,entry,rows,pattern,fee_bps=FEE_BPS,slip_bps=SLIP_BPS):
    # Exclude signal candle and its two immediately preceding candles from swing detection
    # to ensure a confirmed pivot is not inferred using the signal candle itself.
    highs,lows=swings(rows[-70:-1])
    a=atr(rows)
    out={'pattern':pattern,'side':side,'entry_reference':entry,'status':'REVIEW_ONLY'}
    if not a or not highs or not lows:
        return dict(out,reason='NO_CONFIRMED_SWING')
    if side=='LONG':
        stops=[v for v in lows if v<entry]
        targets=[v for v in highs if v>entry]
        stop=max(stops) if stops else None;target=min(targets) if targets else None
        sign=1
    else:
        stops=[v for v in highs if v>entry]
        targets=[v for v in lows if v<entry]
        stop=min(stops) if stops else None;target=max(targets) if targets else None
        sign=-1
    if stop is None or target is None:return dict(out,reason='NO_STRUCTURAL_STOP_OR_TARGET')
    risk=sign*(entry-stop)
    if risk<=0 or risk<MIN_ATR*a:return dict(out,reason='STOP_TOO_NARROW',stop_reference=stop,atr=a)
    rate=(fee_bps+slip_bps)/10000
    loss=risk+rate*(entry+stop)
    cost_r=rate*(entry+stop)/risk
    if cost_r>MAX_COST_R:return dict(out,reason='COST_TOO_HIGH',cost_r=cost_r)
    reward=sign*(target-entry)-rate*(entry+target)
    net_rr=reward/loss
    qty=EQUITY*RISK_PCT/100/loss
    result=dict(out,stop_reference=stop,tp_structural_reference=target,atr=a,
                cost_r=round(cost_r,4),net_rr_estimate=round(net_rr,3),
                base_units_estimate=qty,notional_usdt_estimate=qty*entry,
                risk_budget_usdt=EQUITY*RISK_PCT/100)
    if net_rr<MIN_NET_RR:return dict(result,reason='STRUCTURAL_NET_RR_BELOW_2')
    return dict(result,status='STRUCTURAL_PASS_RESEARCH',reason='STRUCTURAL_SPACE_ONLY_NOT_A_TRADE_SIGNAL')

def evaluate(coin,now):
    h1=fetch(coin,'1H');h4=fetch(coin,'4H')
    close_ms=h1[-1]['ts']+3600000;age=(now-close_ms)/60000
    if age<0 or age>MAX_AGE_MIN:return {'coin':coin,'status':'STALE_REVIEW_ONLY','age_min':round(age,1)}
    eligible=[x for x in h4 if x['ts']+14400000<=close_ms]
    if len(eligible)<60:return {'coin':coin,'status':'INSUFFICIENT_4H'}
    trend=trend4(eligible);found,*_=patterns(h1,trend)
    candidates=[evaluate_candidate(c['side'],h1[-1]['c'],h1,c['pattern']) for c in found]
    return {'coin':coin,'status':'WATCH_RESEARCH' if candidates else 'WAIT','trend4':trend,
            'signal_close_utc':datetime.fromtimestamp(close_ms/1000,timezone.utc).isoformat(),
            'age_min':round(age,1),'candidates':candidates}

def notify(message):
    token=os.getenv('TELEGRAM_BOT_TOKEN');chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:return 'SKIPPED_NO_SECRETS'
    payload=urllib.parse.urlencode({'chat_id':chat,'text':message}).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=payload)
    with urllib.request.urlopen(req,timeout=20) as r:result=json.load(r)
    if not result.get('ok'):raise RuntimeError('Telegram error')
    return 'SENT'

def main():
    now=int(time.time()*1000);rows=[];errors=[]
    for coin in COINS:
        try:rows.append(evaluate(coin,now))
        except Exception as ex:errors.append(f'{coin}: {type(ex).__name__}: {ex}')
    report={'version':'2.3-P.1','mode':'RESEARCH_ONLY_NO_ORDERS','created_utc':datetime.now(timezone.utc).isoformat(),
            'rows':rows,'errors':errors,'assumptions':{'equity':EQUITY,'risk_pct':RISK_PCT,'fee_bps_per_side':FEE_BPS,'slippage_bps_per_side':SLIP_BPS,'min_atr_stop':MIN_ATR,'max_cost_r':MAX_COST_R,'min_net_rr':MIN_NET_RR},
            'limitations':['Swing levels are historical heuristic pivots, not validated support/resistance','No live fills, funding, spread, tick/lot, leverage, liquidation','Trend Pullback previously weak in holdout; structural pass does not validate strategy']}
    Path('scanner_preview_v2_3_p_1_report.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['OKX v2.3-P.1 | STRUCTURAL RESEARCH ONLY | NO ORDERS']
    for row in rows:
        lines.append(f"{row['coin']} {row['status']} | 4H {row.get('trend4','?')}")
        for c in row.get('candidates',[])[:2]:
            if c['status']=='STRUCTURAL_PASS_RESEARCH':
                lines.append(f"  {c['pattern']} {c['side']} | Entry ref {c['entry_reference']:.8g} | Swing SL {c['stop_reference']:.8g} | Swing TP {c['tp_structural_reference']:.8g} | Net RR est {c['net_rr_estimate']:.2f} | Base qty est {c['base_units_estimate']:.5g}")
            else:lines.append(f"  {c['pattern']} {c['side']} | REVIEW ONLY: {c['reason']}")
    lines.append('No entry signals. Fees/slippage assumed. Funding/fills NOT verified.')
    print('\n'.join(lines))
    if os.getenv('SEND_RESEARCH_TELEGRAM','false').lower()=='true':print('Telegram:',notify('\n'.join(lines)))
    if errors or not rows:raise RuntimeError('Missing coin data; see report')
if __name__=='__main__':main()
