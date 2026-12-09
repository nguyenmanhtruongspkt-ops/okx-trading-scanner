"""OKX Price Action Scanner v2.3. Research watchlist only, no orders."""
import json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone
COINS=('BTC','ETH','BNB','SOL','XRP')
API='https://www.okx.com/api/v5/market/candles'

def fetch(coin,bar):
    q=urllib.parse.urlencode({'instId':f'{coin}-USDT-SWAP','bar':bar,'limit':100})
    req=urllib.request.Request(API+'?'+q,headers={'User-Agent':'OKX-Scanner-2.3'})
    with urllib.request.urlopen(req,timeout=25) as response: data=json.load(response)
    if data.get('code')!='0': raise ValueError(str(data.get('msg')))
    rows=[]
    for r in data.get('data',[]):
        if len(r)<9 or r[8]!='1':continue
        v=dict(ts=int(r[0]),o=float(r[1]),h=float(r[2]),l=float(r[3]),c=float(r[4]),volume=float(r[7]))
        if not (0<v['l']<=min(v['o'],v['c'])<=max(v['o'],v['c'])<=v['h']):raise ValueError('Bad OHLC')
        rows.append(v)
    rows.sort(key=lambda x:x['ts'])
    if len(rows)<60 or len({x['ts'] for x in rows})!=len(rows):raise ValueError('Insufficient/duplicate candles')
    return rows

def trend4(rows):
    rows=rows[-65:]; highs=[];lows=[]
    for i in range(2,len(rows)-2):
        window=rows[i-2:i+3]
        if rows[i]['h']==max(x['h'] for x in window) and sum(x['h']==rows[i]['h'] for x in window)==1:highs.append(rows[i]['h'])
        if rows[i]['l']==min(x['l'] for x in window) and sum(x['l']==rows[i]['l'] for x in window)==1:lows.append(rows[i]['l'])
    if len(highs)<2 or len(lows)<2:return 'MIXED'
    if highs[-1]>highs[-2] and lows[-1]>lows[-2]:return 'UP'
    if highs[-1]<highs[-2] and lows[-1]<lows[-2]:return 'DOWN'
    return 'MIXED'

def patterns(rows,trend):
    current,prev=rows[-1],rows[-2]
    prior=rows[-22:-2]
    hi=max(x['h'] for x in prior);lo=min(x['l'] for x in prior)
    avg=sum(x['h']-x['l'] for x in prior)/20
    tol=max(avg*.25,current['c']*.001)
    volume_avg=sum(x['volume'] for x in prior)/20
    volratio=current['volume']/volume_avg if volume_avg else 0
    candle_range=max(current['h']-current['l'],1e-9)
    found=[]
    def add(name,side,score,reason):found.append(dict(pattern=name,side=side,score=score,reason=reason))
    if current['h']>hi+tol*.25 and current['c']<hi and (current['h']-current['c'])/candle_range>=.5:
        add('False Breakout','SHORT',55+(10 if trend=='DOWN' else 0),'Sweep above range, close back inside')
    if current['l']<lo-tol*.25 and current['c']>lo and (current['c']-current['l'])/candle_range>=.5:
        add('False Breakout','LONG',55+(10 if trend=='UP' else 0),'Sweep below range, close back inside')
    older=rows[-23:-3];old_hi=max(x['h'] for x in older);old_lo=min(x['l'] for x in older)
    if prev['c']>old_hi and current['l']<=old_hi+tol and current['c']>old_hi and current['c']>current['o']:
        add('Breakout & Retest','LONG',65+(10 if trend=='UP' else 0),'Retest of broken resistance')
    if prev['c']<old_lo and current['h']>=old_lo-tol and current['c']<old_lo and current['c']<current['o']:
        add('Breakout & Retest','SHORT',65+(10 if trend=='DOWN' else 0),'Retest of broken support')
    mean=sum(x['c'] for x in rows[-21:-1])/20
    if trend=='UP' and prev['c']>mean and current['l']<=mean+tol and current['c']>mean and current['c']>current['o']:
        add('Trend Pullback','LONG',55+(10 if volratio>=1 else 0),'Bullish bounce near 20-bar mean proxy')
    if trend=='DOWN' and prev['c']<mean and current['h']>=mean-tol and current['c']<mean and current['c']<current['o']:
        add('Trend Pullback','SHORT',55+(10 if volratio>=1 else 0),'Bearish rejection near 20-bar mean proxy')
    if trend=='MIXED' and 0<hi-lo<=7*avg:
        if current['l']<=lo+tol and current['c']>current['o'] and (current['c']-current['l'])/candle_range>.65:
            add('Range Reversal','LONG',55,'Bullish rejection at range low')
        if current['h']>=hi-tol and current['c']<current['o'] and (current['h']-current['c'])/candle_range>.65:
            add('Range Reversal','SHORT',55,'Bearish rejection at range high')
    context=(25 if trend!='MIXED' else 10)+(10 if volratio>=1 else 0)+(10 if min(abs(current['c']-hi),abs(current['c']-lo))<=avg else 0)
    return found,context,lo,hi,avg

def lifecycle(rows,trend):
    events=[]
    for age in range(8,-1,-1):
        history=rows[:-age] if age else rows
        if len(history)<60:continue
        found,_,_,_,_=patterns(history,trend)
        for e in found:events.append(dict(e,age_bars=age,signal_close=history[-1]['c'],signal_ts=history[-1]['ts']))
    events.sort(key=lambda e:(e['signal_ts'],e['score']),reverse=True)
    avg=sum(x['h']-x['l'] for x in rows[-21:-1])/20
    for e in events:
        age=e['age_bars']; after=rows[-age:] if age else []
        ref=e['signal_close'];buffer=max(.5*avg,.002*ref)
        if e['side']=='LONG':
            invalid=any(x['c']<ref-buffer for x in after)
            follow=any(x['c']>ref+.25*avg for x in after)
        else:
            invalid=any(x['c']>ref+buffer for x in after)
            follow=any(x['c']<ref-.25*avg for x in after)
        state='INVALIDATED' if invalid else 'EXPIRED' if age>6 else 'DEVELOPING' if age==0 else 'CONFIRMED (HEURISTIC)' if follow else 'WATCH'
        e['lifecycle']=state
        if state not in ('INVALIDATED','EXPIRED'):return e
    return None

def assess(coin,now_ms):
    h1=fetch(coin,'1H');h4=fetch(coin,'4H')
    trend=trend4(h4);_,context,lo,hi,_=patterns(h1,trend)
    event=lifecycle(h1,trend)
    age_min=(now_ms-(h1[-1]['ts']+3600000))/60000
    stale=age_min< -2 or age_min>20
    state='STALE / REVIEW ONLY' if stale else event['lifecycle'] if event else 'WAIT'
    return dict(coin=coin,close=h1[-1]['c'],trend4=trend,context_score=context,
                setup_score=event['score'] if event else 0,status=state,
                setup=event,support=lo,resistance=hi,candle_age_min=round(age_min,1),
                note='Historical lifecycle reconstructed using current 4H trend; not suitable for backtesting without lookahead correction')

def notify(text):
    token=os.getenv('TELEGRAM_BOT_TOKEN');chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('Telegram secrets missing');return
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=urllib.parse.urlencode({'chat_id':chat,'text':text}).encode())
    with urllib.request.urlopen(req,timeout=25) as response:reply=json.load(response)
    if not reply.get('ok'):raise RuntimeError('Telegram rejected message')

def main():
    now=datetime.now(timezone.utc);results=[];errors=[]
    for coin in COINS:
        try:results.append(assess(coin,int(now.timestamp()*1000)))
        except Exception as exc:errors.append(f'{coin}: {exc}')
        time.sleep(.3)
    results.sort(key=lambda x:(x['setup_score'],x['context_score']),reverse=True)
    report=dict(version='2.3',generated_utc=now.isoformat(),results=results,errors=errors,
                disclaimer='Research only. No entry/SL/TP, orders or verified win probabilities.')
    with open('report.json','w',encoding='utf-8') as f:json.dump(report,f,indent=2,ensure_ascii=False)
    lines=['OKX PA Scanner v2.3 | '+now.strftime('%Y-%m-%d %H:%M UTC'),'RESEARCH WATCHLIST ONLY - no orders / entry signals']
    for r in results:
        s=r['setup'];label=(s['pattern']+' '+s['side']+' | '+str(s['age_bars'])+' bars old') if s else 'No active candidate in last 9 candles'
        lines.append(f"{r['coin']}: {r['status']} | 4H {r['trend4']} | Context {r['context_score']}/45 | Setup {r['setup_score']}/85")
        lines.append(f"  {label} | Close {r['close']:g} | S/R {r['support']:g}/{r['resistance']:g} | Candle age {r['candle_age_min']:g}m")
    if errors:lines.append('ERRORS: '+'; '.join(errors))
    lines.append('Heuristic reconstruction, NOT validated. Late data = review only. Confirm live price, SL, net R:R, fees and funding.')
    print('\n'.join(lines))
    if not results:raise RuntimeError('No usable market data')
    notify('\n'.join(lines))
if __name__=='__main__':main()
