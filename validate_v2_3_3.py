"""v2.3.3 historical replay, chronological holdout, research only."""
import csv, json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from scanner import COINS, patterns, trend4

API='https://www.okx.com/api/v5/market/history-candles'
N1=int(os.getenv('H1_BARS','2000'))
N4=int(os.getenv('H4_BARS','650'))
FEE=float(os.getenv('FEE_BPS','5'))
SLIP=float(os.getenv('SLIPPAGE_BPS','2'))
MAX_COST_R=float(os.getenv('MAX_COST_R','0.25'))
MIN_STOP_ATR=float(os.getenv('MIN_STOP_ATR','0.5'))
HORIZON=6
assert 300<=N1<=10000 and 150<=N4<=3000
assert 0<=FEE<=100 and 0<=SLIP<=100 and 0<MAX_COST_R<=3 and 0<MIN_STOP_ATR<=5

def request_page(coin,bar,after=None):
    args={'instId':f'{coin}-USDT-SWAP','bar':bar,'limit':'100'}
    if after is not None:args['after']=str(after)
    url=API+'?'+urllib.parse.urlencode(args)
    last=None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'OKX-Research-2.3.3'}),timeout=25) as r:
                data=json.load(r)
            if data.get('code')!='0':raise ValueError(str(data.get('msg')))
            return data.get('data',[])
        except Exception as e:
            last=e;time.sleep(1.5*(attempt+1))
    raise RuntimeError(f'API pagination failed {coin} {bar}: {last}')

def history(coin,bar,count):
    rows={};cursor=None
    while len(rows)<count:
        page=request_page(coin,bar,cursor)
        if not page:break
        timestamps=[]
        for r in page:
            if len(r)<9:continue
            ts=int(r[0]);timestamps.append(ts)
            if r[8]!='1':continue
            x=dict(ts=ts,o=float(r[1]),h=float(r[2]),l=float(r[3]),c=float(r[4]),volume=float(r[7]))
            if not (0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h']):raise ValueError('Bad OHLC')
            rows[ts]=x
        if not timestamps:break
        next_cursor=min(timestamps)
        if cursor is not None and next_cursor>=cursor:raise ValueError('Pagination stalled')
        cursor=next_cursor
        if len(page)<100:break
        time.sleep(.15)
    ordered=[rows[k] for k in sorted(rows)]
    if len(ordered)>count:ordered=ordered[-count:]
    step={'1H':3600000,'4H':14400000}[bar]
    gaps=[(ordered[i-1]['ts'],ordered[i]['ts']) for i in range(1,len(ordered)) if ordered[i]['ts']-ordered[i-1]['ts']!=step]
    if gaps:raise ValueError(f'{coin} {bar}: {len(gaps)} candle gaps, first={gaps[0]}')
    return ordered

def atr(rows,n=14):
    if len(rows)<n+1:return None
    tr=[]
    for i in range(len(rows)-n,len(rows)):
        x=rows[i];prev=rows[i-1]['c']
        tr.append(max(x['h']-x['l'],abs(x['h']-prev),abs(x['l']-prev)))
    return sum(tr)/n

def simulate(h1,i,candidate):
    bar=h1[i];entry=bar['c'];side=candidate['side'];sign=1 if side=='LONG' else -1
    stop=bar['l'] if sign==1 else bar['h'];risk=abs(entry-stop)
    a=atr(h1[:i+1]);cost=(FEE+SLIP)/10000*(entry+entry)
    if not a or risk<=0 or risk<a*MIN_STOP_ATR or cost/risk>MAX_COST_R:return None
    target=entry+sign*2*risk
    if target<=0:return None
    mfe=0.;mae=0.;outcome='TIME_EXIT';exit_price=None;exit_idx=None
    for j in range(i+1,min(i+HORIZON+1,len(h1))):
        x=h1[j]
        stop_hit=x['l']<=stop if sign==1 else x['h']>=stop
        target_hit=x['h']>=target if sign==1 else x['l']<=target
        if stop_hit:outcome='STOP_FIRST';exit_price=stop
        elif target_hit:outcome='TARGET_FIRST';exit_price=target
        else:outcome='TIME_EXIT';exit_price=x['c']
        # OHLC cannot resolve intrabar order. Excursions capped at exit barrier.
        best=(min(x['h'],target) if sign==1 else max(x['l'],target)) if outcome=='STOP_FIRST' else (target if outcome=='TARGET_FIRST' else (x['h'] if sign==1 else x['l']))
        worst=stop if outcome=='STOP_FIRST' else ((max(x['l'],stop) if sign==1 else min(x['h'],stop)) if outcome=='TARGET_FIRST' else (x['l'] if sign==1 else x['h']))
        mfe=max(mfe,sign*(best-entry)/risk);mae=min(mae,sign*(worst-entry)/risk)
        exit_idx=j
        if outcome!='TIME_EXIT':break
    if exit_idx is None:return None
    cost_r=(FEE+SLIP)/10000*(entry+exit_price)/risk
    return dict(signal_utc=datetime.fromtimestamp((bar['ts']+3600000)/1000,timezone.utc).isoformat(),
                pattern=candidate['pattern'],side=side,trend=candidate['trend'],outcome=outcome,
                entry_proxy=entry,stop_proxy=stop,exit_proxy=exit_price,hold_bars=exit_idx-i,
                gross_r=round(sign*(exit_price-entry)/risk,4),cost_r=round(cost_r,4),
                net_r=round(sign*(exit_price-entry)/risk-cost_r,4),mfe_r=round(mfe,4),mae_r=round(mae,4),exit_index=exit_idx)

def replay(h1,h4,coin):
    trades=[];i=65;h4_idx=0
    while i<len(h1)-HORIZON:
        close_ts=h1[i]['ts']+3600000
        while h4_idx<len(h4) and h4[h4_idx]['ts']+14400000<=close_ts:h4_idx+=1
        if h4_idx<60:i+=1;continue
        trend=trend4(h4[:h4_idx])
        candidates,_,_,_,_=patterns(h1[:i+1],trend)
        candidates.sort(key=lambda x:(-x['score'],x['pattern'],x['side']))
        selected=None
        for c in candidates:
            selected=simulate(h1,i,dict(c,trend=trend))
            if selected:break
        if selected:
            selected['coin']=coin;selected['signal_ts']=close_ts;trades.append(selected)
            i=selected['exit_index']+1
        else:i+=1
    # Chronological fixed 70/30 split, not a parameter optimization or walk-forward tuning.
    cutoff=h1[int(len(h1)*.7)]['ts']
    for t in trades:t['split']='HOLDOUT_30' if t['signal_ts']>=cutoff else 'DEVELOPMENT_70'
    return trades

def aggregate(rows):
    if not rows:return dict(events=0,net_r_sum=0,avg_net_r=None,target_first=0,stop_first=0,time_exit=0)
    return dict(events=len(rows),net_r_sum=round(sum(x['net_r'] for x in rows),4),
                avg_net_r=round(sum(x['net_r'] for x in rows)/len(rows),4),
                target_first=sum(x['outcome']=='TARGET_FIRST' for x in rows),
                stop_first=sum(x['outcome']=='STOP_FIRST' for x in rows),
                time_exit=sum(x['outcome']=='TIME_EXIT' for x in rows))

def main():
    all_trades=[];coverage={};errors=[]
    for coin in COINS:
        try:
            h1=history(coin,'1H',N1);h4=history(coin,'4H',N4)
            if len(h1)<300 or len(h4)<150:raise ValueError('Too little continuous history')
            trades=replay(h1,h4,coin);all_trades+=trades
            coverage[coin]=dict(h1=len(h1),h4=len(h4),trades=len(trades),start_utc=datetime.fromtimestamp(h1[0]['ts']/1000,timezone.utc).isoformat())
        except Exception as e:errors.append(f'{coin}: {e}')
    fields=['coin','signal_utc','split','pattern','side','trend','outcome','entry_proxy','stop_proxy','exit_proxy','hold_bars','gross_r','cost_r','net_r','mfe_r','mae_r']
    with open('events_v2_3_3.csv','w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for t in all_trades:w.writerow({k:t[k] for k in fields})
    groups={}
    for coin in COINS:
        groups[coin]={part:aggregate([x for x in all_trades if x['coin']==coin and x['split']==part]) for part in ('DEVELOPMENT_70','HOLDOUT_30')}
    report=dict(version='2.3.3',generated_utc=datetime.now(timezone.utc).isoformat(),coverage=coverage,
                filters=dict(min_stop_atr=MIN_STOP_ATR,max_cost_r=MAX_COST_R,fee_bps_per_side=FEE,slippage_bps_per_side=SLIP),
                total=aggregate(all_trades),groups=groups,errors=errors,
                limitations=['Fixed 70/30 chronological holdout is not walk-forward optimization',
                             'No funding, contract sizing, true fills, liquidation, spread or 15M confirmation',
                             'No cross-coin overlap control; per-coin nonoverlap only',
                             'OHLC cannot resolve intrabar order; stop-first assumption',
                             'Parameters are research assumptions; do not infer live profitability'])
    with open('report_v2_3_3.json','w',encoding='utf-8') as f:json.dump(report,f,indent=2,ensure_ascii=False)
    print(json.dumps({'total':report['total'],'coverage':coverage,'errors':errors},indent=2))
    if not coverage:raise RuntimeError('No valid continuous history')
if __name__=='__main__':main()
