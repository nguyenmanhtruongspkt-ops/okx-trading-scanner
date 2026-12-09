import os, json, time, urllib.parse, urllib.request
from datetime import datetime, timezone

COINS = ['BTC','ETH','BNB','SOL','XRP']
BASE = 'https://www.okx.com/api/v5/market/candles'

def get_candles(coin, bar):
    q = urllib.parse.urlencode({'instId': f'{coin}-USDT-SWAP', 'bar':bar, 'limit':'100'})
    req = urllib.request.Request(BASE+'?'+q, headers={'User-Agent':'OKX-Scanner/1.0'})
    with urllib.request.urlopen(req, timeout=20) as response:
        payload = json.load(response)
    if payload.get('code') != '0':
        raise RuntimeError(f'OKX error: {payload.get("msg")}')
    rows = [dict(ts=int(r[0]), open=float(r[1]), high=float(r[2]), low=float(r[3]), close=float(r[4]), volume=float(r[7])) for r in payload['data'] if r[8]=='1']
    rows.sort(key=lambda x:x['ts'])
    if len(rows)<50: raise RuntimeError('Insufficient completed candles')
    return rows

def assess(coin):
    h1 = get_candles(coin,'1H'); h4=get_candles(coin,'4H')
    c=h1[-1]['close']; recent=h1[-21:-1]
    hi=max(x['high'] for x in recent); lo=min(x['low'] for x in recent)
    trend='UP' if h4[-1]['close']>h4[-21]['close'] else 'DOWN'
    # Watch-only screening: no confirmed entry signal or fabricated probability.
    watch='LONG breakout watch' if c>hi and trend=='UP' else ('SHORT breakdown watch' if c<lo and trend=='DOWN' else 'WAIT')
    return {'coin':coin,'close':c,'trend_4h':trend,'watch':watch,'range_high':hi,'range_low':lo,'last_1h_utc':datetime.fromtimestamp(h1[-1]['ts']/1000,timezone.utc).isoformat()}

def telegram(text):
    token=os.environ.get('TELEGRAM_BOT_TOKEN'); chat=os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('Telegram secrets missing; report saved only'); return
    url=f'https://api.telegram.org/bot{token}/sendMessage'
    data=urllib.parse.urlencode({'chat_id':chat,'text':text}).encode()
    with urllib.request.urlopen(urllib.request.Request(url,data=data),timeout=20) as r:
        result=json.load(r)
    if not result.get('ok'): raise RuntimeError('Telegram send failed')

def main():
    results=[]; errors=[]
    for coin in COINS:
        try: results.append(assess(coin))
        except Exception as e: errors.append(f'{coin}: {e}')
        time.sleep(.3)
    report={'generated_utc':datetime.now(timezone.utc).isoformat(),'results':results,'errors':errors,'note':'Watchlist only, not a trade signal. No entry/SL/TP without setup validation.'}
    with open('report.json','w') as f: json.dump(report,f,indent=2)
    lines=['OKX 1H/4H watchlist | '+report['generated_utc'][:16]+' UTC']
    for x in results: lines.append(f"{x['coin']}: {x['watch']} | 4H {x['trend_4h']} | close {x['close']:g}")
    if errors: lines.append('Data errors: '+ '; '.join(errors))
    lines.append('WATCH only. Confirm price action, R:R, fees and funding before any trade.')
    print('\n'.join(lines))
    if not results: raise RuntimeError('No valid OKX data')
    telegram('\n'.join(lines))

if __name__=='__main__': main()
