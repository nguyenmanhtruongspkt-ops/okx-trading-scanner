"""Independent QA.2: prefix-only historical candle replay + look-ahead and restart audits.
Never writes prospective state; historical data supplied as optional CSV files.
"""
import csv, json, sys, copy, hashlib
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
import scanner
import prospective_v2_3_6 as engine

ROOT=Path(__file__).resolve().parent
H=3600000
FIELDS=['coin','signal_close_utc','trend','side','entry_proxy','stop_proxy','target_proxy','outcome','net_r','hold_bars']
checks=[];events=[]
def record(name,ok,detail):
    checks.append({'test':name,'status':'PASS' if ok else 'FAIL','detail':str(detail)})

def read_candles(path,step):
    with path.open(newline='') as f: raw=list(csv.DictReader(f))
    required={'ts','o','h','l','c','volume'}
    if not raw or not required.issubset(raw[0]):raise ValueError(f'{path}: columns required {sorted(required)}')
    rows=[]
    for r in raw:
        x={k:(int(r[k]) if k=='ts' else float(r[k])) for k in required}
        if not (0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h']):raise ValueError('Invalid OHLC')
        rows.append(x)
    rows.sort(key=lambda x:x['ts'])
    if any(rows[i]['ts']-rows[i-1]['ts']!=step for i in range(1,len(rows))):raise ValueError('Missing/duplicate candle')
    return rows

def audit(coin,h1,h4):
    if len(h1)<90 or len(h4)<65:raise ValueError('Need >=90 1H and >=65 4H candles')
    signals=[]
    for i in range(65,len(h1)-7):
        close=h1[i]['ts']+H
        eligible=[x for x in h4 if x['ts']+4*H<=close]
        if len(eligible)<60:continue
        trend=scanner.trend4(eligible)
        cands,*_=scanner.patterns(h1[:i+1],trend)
        selected=[x for x in cands if x['pattern']=='Breakout & Retest' and x['side']=='SHORT']
        if not selected:continue
        # Verify prefix-invariance by perturbing all later 1H/4H candles.
        future1=copy.deepcopy(h1);future4=copy.deepcopy(h4)
        for x in future1[i+1:]:x.update(o=999,h=1001,l=998,c=999,volume=1)
        for x in future4:
            if x['ts']+4*H>close:x.update(o=999,h=1001,l=998,c=999,volume=1)
        eligible2=[x for x in future4 if x['ts']+4*H<=close]
        t2=scanner.trend4(eligible2)
        c2,*_=scanner.patterns(future1[:i+1],t2)
        assert t2==trend and [(x['pattern'],x['side']) for x in c2]==[(x['pattern'],x['side']) for x in cands], 'LOOK_AHEAD_DETECTED'
        signals.append((i,close,trend))
    record(f'{coin}-lookahead-prefix',True,f'{len(signals)} H7 signals unchanged by future perturbation')
    # Replay using engine.process with progressively revealed bars; NEVER modify live state.
    state={'freeze_ms':h1[64]['ts']+H-1,'last_seen':{},'events':[]}
    for i in range(65,len(h1)):
        now=h1[i]['ts']+H
        known4=[x for x in h4 if x['ts']+4*H<=now]
        if len(known4)<60:continue
        with patch.object(engine,'HOUR',H):
            engine.process(state,{coin:(h1[:i+1],known4)},now)
    # Repeat final invocation and verify no duplicate events or changes to terminal outcomes.
    before=json.dumps(state,sort_keys=True)
    engine.process(state,{coin:(h1, [x for x in h4 if x['ts']+4*H<=h1[-1]['ts']+H])},h1[-1]['ts']+H)
    after=json.dumps(state,sort_keys=True)
    record(f'{coin}-restart-idempotence',before==after,'same state after identical repeated call')
    for e in state['events']:
        if e['status']=='CLOSED':
            events.append({k:v for k,v in dict(coin=coin,signal_close_utc=e['signal_utc'],trend=e['trend'],side='SHORT',entry_proxy=e['entry_proxy'],stop_proxy=e['stop_proxy'],target_proxy=e['target_proxy'],outcome=e['outcome'],net_r=e['net_r'],hold_bars=e['hold_bars']).items()})
    record(f'{coin}-lifecycle',True,f"{len(state['events'])} candidates; {sum(e['status']=='CLOSED' for e in state['events'])} closed")

def main():
    try:
        for coin in scanner.COINS:
            p1=ROOT/'qa_history'/f'{coin}_1H.csv';p4=ROOT/'qa_history'/f'{coin}_4H.csv'
            if not p1.exists() or not p4.exists():
                checks.append({'test':f'{coin}-historical-replay','status':'SKIP','detail':'Provide qa_history/COIN_1H.csv and COIN_4H.csv; no fabricated market history'});continue
            try:audit(coin,read_candles(p1,H),read_candles(p4,4*H))
            except Exception as ex:record(f'{coin}-historical-replay',False,f'{type(ex).__name__}: {ex}')
        # Always execute a deterministic synthetic replay, so workflow is informative without historical inputs.
        start=1800000000000
        h1=[dict(ts=start+i*H,o=100.,h=101.,l=99.,c=100.,volume=100.) for i in range(95)]
        h4=[dict(ts=start+(i-100)*4*H,o=100.,h=102.,l=98.,c=100.,volume=100.) for i in range(120)]
        # No forced candidate: test chronology and repeatability without manufacturing a performance result.
        audit('SYNTHETIC',h1,h4)
    except Exception as ex:record('synthetic-replay',False,f'{type(ex).__name__}: {ex}')
    report={'version':'2.3.6-QA.2','checks':checks,'pass':sum(x['status']=='PASS' for x in checks),'fail':sum(x['status']=='FAIL' for x in checks),'skip':sum(x['status']=='SKIP' for x in checks),'historical_closed':len(events),'scope':'Historical replay is diagnostic only; old data cannot validate H7 profitability. No live state writes.'}
    (ROOT/'qa_report_v2_3_6_2.json').write_text(json.dumps(report,indent=2)+'\n')
    with (ROOT/'qa_checks_v2_3_6_2.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,['test','status','detail']);w.writeheader();w.writerows(checks)
    with (ROOT/'qa_replay_events_v2_3_6_2.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader();w.writerows(events)
    print(json.dumps(report,indent=2))
    if report['fail']:sys.exit(1)
if __name__=='__main__':main()
