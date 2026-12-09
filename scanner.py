"""OKX price-action research scanner. No order placement; heuristic scores are NOT probabilities."""
import json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone

COINS = ('BTC','ETH','BNB','SOL','XRP')
BASE = 'https://www.okx.com/api/v5/market/candles'
RISK_USDT = 350 * 0.005
MIN_RR = 2.0

def fetch(coin, bar):
    query = urllib.parse.urlencode({'instId':f'{coin}-USDT-SWAP','bar':bar,'limit':100})
    req = urllib.request.Request(BASE+'?'+query,headers={'User-Agent':'OKX-PA-Scanner/2.0'})
    with urllib.request.urlopen(req, timeout=20) as r: payload=json.load(r)
    if payload.get('code')!='0': raise ValueError('OKX response: '+str(payload.get('msg')))
    rows=[]
    for x in payload.get('data',[]):
        if x[8]!='1': continue
        rows.append({'ts':int(x[0]),'o':float(x[1]),'h':float(x[2]),'l':float(x[3]),'c':float(x[4]),'vol_usdt':float(x[7])})
    rows.sort(key=lambda x:x['ts'])
    if len(rows)<55: raise ValueError('Fewer than 55 confirmed candles')
    period_ms={'15m':900000,'1H':3600000,'4H':14400000}[bar]
    if int(time.time()*1000)-rows[-1]['ts']>period_ms*4: raise ValueError('Stale candles')
    return rows

def atr(rows,n=14):
    tr=[]
    for a,b in zip(rows[-n-1:-1],rows[-n:]):
        tr.append(max(b['h']-b['l'],abs(b['h']-a['c']),abs(b['l']-a['c'])))
    return sum(tr)/len(tr)

def evaluate(coin):
    h4=fetch(coin,'4H'); h1=fetch(coin,'1H'); m15=fetch(coin,'15m')
    last=h1[-1]; previous=h1[-2]; context=h1[-22:-2]
    resistance=max(x['h'] for x in context); support=min(x['l'] for x in context)
    a=atr(h1); price=last['c']
    trend='UP' if h4[-1]['c']>h4[-21]['c'] and h4[-1]['c']>h4[-6]['c'] else ('DOWN' if h4[-1]['c']<h4[-21]['c'] and h4[-1]['c']<h4[-6]['c'] else 'MIXED')
    body=abs(last['c']-last['o']); rng=max(last['h']-last['l'],1e-12)
    avgvol=sum(x['vol_usdt'] for x in h1[-21:-1])/20
    vol_ratio=last['vol_usdt']/max(avgvol,1)
    # Price action: confirmed close outside prior 20-bar range, strong body, 4H agreement.
    direction=None; level=None
    if price>resistance and last['c']>last['o'] and trend=='UP': direction='LONG'; level=resistance
    elif price<support and last['c']<last['o'] and trend=='DOWN': direction='SHORT'; level=support
    # Require candle body and volume; retest is NOT yet validated.
    score=0; reason=[]
    if direction:
        score=40
        score+=20 # 4H trend agreement
        if body/rng>=0.55: score+=15
        else: reason.append('Weak breakout candle')
        if vol_ratio>=1.2: score+=10
        else: reason.append('Volume not elevated')
        if abs(price-level)>=0.15*a: score+=10
        if m15[-1]['c']>m15[-5]['c'] and direction=='LONG' or m15[-1]['c']<m15[-5]['c'] and direction=='SHORT': score+=5
    result={'coin':coin,'trend_4h':trend,'last_1h_close':price,'last_1h_utc':datetime.fromtimestamp(last['ts']/1000,timezone.utc).isoformat(),'support_20h':round(support,6),'resistance_20h':round(resistance,6),'atr_1h':round(a,6),'volume_ratio':round(vol_ratio,2),'direction':direction or 'WAIT','score':score,'status':'WAIT','reason':reason}
    if not direction: result['reason']=['No aligned confirmed 1H range breakout']; return result
    # Stops behind breakout bar / structure, with ATR buffer; target is hypothetical 2R, not verified resistance.
    buffer=0.15*a
    stop=min(last['l'],level)-buffer if direction=='LONG' else max(last['h'],level)+buffer
    distance=abs(price-stop)
    if distance<=0 or distance/price>0.05: result['reason'].append('Invalid or wide stop'); return result
    target=price+(2*distance if direction=='LONG' else -2*distance)
    qty=RISK_USDT/distance
    result.update({'entry_reference':round(price,6),'stop_reference':round(stop,6),'target_2R_reference':round(target,6),'risk_usdt_before_costs':RISK_USDT,'base_qty_reference':round(qty,8),'notional_usdt_reference':round(qty*price,2),'margin_at_3x_reference':round(qty*price/3,2),'rr_gross':2.0})
    # No automatic executable alert: breakout alone is insufficient without retest, cost & contract checks.
    result['status']='WATCH_RETEST' if score>=85 else 'WAIT'
    result['reason'].append('Retest, fee/funding, contract lot size and liquidation NOT verified')
    return result

def send_telegram(message):
    token=os.environ.get('TELEGRAM_BOT_TOKEN'); chat=os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat: print('Telegram secrets absent; report only'); return
    url='https://api.telegram.org/bot'+token+'/sendMessage'
    data=urllib.parse.urlencode({'chat_id':chat,'text':message}).encode()
    with urllib.request.urlopen(urllib.request.Request(url,data=data),timeout=20) as r:
        response=json.load(r)
    if not response.get('ok'): raise RuntimeError('Telegram rejected message')

def main():
    results=[]; errors=[]
    for coin in COINS:
        try: results.append(evaluate(coin))
        except Exception as e: errors.append(f'{coin}: {type(e).__name__}: {e}')
        time.sleep(.3)
    results.sort(key=lambda r:r['score'],reverse=True)
    report={'generated_utc':datetime.now(timezone.utc).isoformat(),'method':'heuristic breakout watch, not backtested, not trade signals','results':results,'errors':errors}
    with open('report.json','w',encoding='utf-8') as f: json.dump(report,f,indent=2,ensure_ascii=False)
    if not results: raise RuntimeError('All market fetches failed: '+'; '.join(errors))
    lines=['OKX PA Scanner v2 | '+report['generated_utc'][:16]+' UTC','WATCHLIST ONLY - no orders / no entry signals']
    for r in results:
        lines.append(f"{r['coin']}: {r['direction']} | {r['score']}/100 | {r['status']} | 4H {r['trend_4h']} | close {r['last_1h_close']:g}")
    if errors: lines.append('Errors: '+'; '.join(errors))
    lines.append('Scores are rule-based, NOT win probabilities. Validate retest, fees, funding, sizing and stop manually.')
    message='\n'.join(lines)
    print(message)
    send_telegram(message)

if __name__=='__main__': main()
