"""v2.3.1 event-study validation. Not a trading strategy or performance claim."""
import csv, json, math, time
from datetime import datetime, timezone
from scanner import fetch, trend4, patterns, COINS

HORIZON=6

def historical_trend(h4, signal_close_ms):
    # Only 4H candles whose END <= the evaluated 1H candle close.
    available=[x for x in h4 if x['ts']+4*3600000 <= signal_close_ms]
    return trend4(available) if len(available)>=60 else None

def event_study(h1,h4,coin):
    events=[]
    for i in range(25,len(h1)-HORIZON):
        history=h1[:i+1]
        candle=h1[i]
        t=historical_trend(h4,candle['ts']+3600000)
        if t is None:continue
        candidates,_,_,_,_=patterns(history,t)
        for e in candidates:
            side=e['side']; entry=candle['c']
            # Research-only stop proxy at signal candle extreme, not a real order.
            stop=candle['l'] if side=='LONG' else candle['h']
            risk=abs(entry-stop)
            if risk<=0:continue
            target=entry+2*risk if side=='LONG' else entry-2*risk
            future=h1[i+1:i+1+HORIZON]
            outcome='UNRESOLVED'
            for bar in future:
                stop_hit=bar['l']<=stop if side=='LONG' else bar['h']>=stop
                target_hit=bar['h']>=target if side=='LONG' else bar['l']<=target
                # Conservative if both levels touched in same candle: stop first.
                if stop_hit:outcome='STOP_FIRST';break
                if target_hit:outcome='TARGET_FIRST';break
            signed=lambda p:(p-entry)/risk if side=='LONG' else (entry-p)/risk
            mfe=max(max(signed(b['h']),signed(b['l'])) for b in future)
            mae=min(min(signed(b['h']),signed(b['l'])) for b in future)
            events.append(dict(coin=coin,signal_utc=datetime.fromtimestamp(candle['ts']/1000,timezone.utc).isoformat(),
                               pattern=e['pattern'],side=side,trend_at_signal=t,score=e['score'],
                               entry_proxy=entry,stop_proxy=stop,target_2r_proxy=target,
                               outcome=outcome,mfe_r=round(mfe,3),mae_r=round(mae,3)))
    return events

def main():
    events=[];errors=[];coverage={}
    for coin in COINS:
        try:
            h1=fetch(coin,'1H');h4=fetch(coin,'4H')
            part=event_study(h1,h4,coin)
            coverage[coin]={'h1_completed':len(h1),'h4_completed':len(h4),'events':len(part)}
            events.extend(part)
        except Exception as exc:errors.append(f'{coin}: {exc}')
        time.sleep(.25)
    fields=['coin','signal_utc','pattern','side','trend_at_signal','score','entry_proxy','stop_proxy','target_2r_proxy','outcome','mfe_r','mae_r']
    with open('validation_events.csv','w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(events)
    groups={}
    for e in events:
        key=e['coin']+' | '+e['pattern']+' | '+e['side']
        group=groups.setdefault(key,dict(total=0,target_first=0,stop_first=0,unresolved=0))
        group['total']+=1
        group['target_first']+=e['outcome']=='TARGET_FIRST'
        group['stop_first']+=e['outcome']=='STOP_FIRST'
        group['unresolved']+=e['outcome']=='UNRESOLVED'
    report=dict(version='2.3.1',generated_utc=datetime.now(timezone.utc).isoformat(),coverage=coverage,
                events=len(events),groups=groups,errors=errors,
                limitations=['Event study only; no actual fills, spreads, fees, funding or slippage',
                             'Entry at signal candle close and stop at signal extreme are research proxies',
                             'Only 100 candles per timeframe; sample is inadequate for statistical conclusions',
                             'Uses past completed 4H candles at each historical 1H signal to avoid future trend leakage',
                             'Same-candle stop and target collision counted as stop first',
                             'Overlapping events are not independent; no annualized returns or win probabilities'])
    with open('validation_report.json','w',encoding='utf-8') as f:json.dump(report,f,indent=2,ensure_ascii=False)
    print('v2.3.1 event study:',len(events),'events; errors:',errors)
    for k,v in groups.items():print(k,v)
    print('Not a trade signal or validated backtest. Inspect artifacts.')
    if not coverage:raise RuntimeError('No valid OKX data')
if __name__=='__main__':main()
