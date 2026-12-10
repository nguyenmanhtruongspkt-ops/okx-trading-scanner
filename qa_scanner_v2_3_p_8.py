"""P.8 read-only structural audit. Freeze candles, replay P.7, audit alternatives.
No orders, no strategy changes, no promotion of rejected candidates.
"""
import csv, json, hashlib, sys, math, collections
from pathlib import Path
from datetime import datetime, timezone
import qa_scanner_v2_3_p_7 as p7

OUT=Path('p8_snapshot.json')
def canonical(x): return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(x): return hashlib.sha256(canonical(x).encode()).hexdigest()
def finite(x):
    try:
        y=float(x);return y if math.isfinite(y) else None
    except (ValueError,TypeError):return None

def independent_pivots(candles,close):
    # Independent implementation: use only bars fully closed before signal,
    # 2 left + 2 right confirmation, and latest 69 pre-signal bars.
    eligible=[b for b in candles if int(b['ts'])+3600000<=close]
    window=eligible[-69:]
    highs=[];lows=[]
    for i in range(2,len(window)-2):
        bar=window[i]; region=window[i-2:i+3]
        if sum(b['h']>=bar['h'] for b in region)==1:highs.append((float(bar['h']),int(bar['ts'])))
        if sum(b['l']<=bar['l'] for b in region)==1:lows.append((float(bar['l']),int(bar['ts'])))
    return highs,lows

def audit():
    snapshot={}
    if OUT.exists():
        snapshot=json.loads(OUT.read_text())
        if snapshot.get('schema')!='p8-candles-v1':raise ValueError('Unsupported snapshot schema')
    else:
        original=p7.fetch
        def capture(coin,tf,n):
            bars=original(coin,tf,n)
            snapshot[f'{coin}:{tf}']=bars
            return bars
        p7.fetch=capture
        for coin in p7.COINS:
            for tf,n in [('1H',1000),('4H',400)]:capture(coin,tf,n)
        p7.fetch=original
        snapshot['schema']='p8-candles-v1'
        OUT.write_text(canonical(snapshot)+'\n')
    raw={k:v for k,v in snapshot.items() if k!='schema'}
    expected={f'{c}:{tf}' for c in p7.COINS for tf in ('1H','4H')}
    if set(raw)!=expected:raise ValueError('Incomplete candle snapshot')
    for key,bars in raw.items():
        if len(bars)<120:raise ValueError('Insufficient candles: '+key)
        if bars!=sorted(bars,key=lambda b:b['ts']):raise ValueError('Unsorted candles: '+key)
    p7.fetch=lambda coin,tf,n:raw[f'{coin}:{tf}']
    rc=p7.main()
    if rc:raise ValueError('P.7 baseline replay failed')
    events=list(csv.DictReader(open('qa_scanner_v2_3_p_7_events.csv',newline='')))
    records=[];mismatches=[];counters=collections.Counter()
    for r in events:
        coin=r['coin'];close=int(datetime.fromisoformat(r['signal_close_utc']).timestamp()*1000)
        highs,lows=independent_pivots(raw[f'{coin}:1H'],close)
        entry=finite(r['entry']); stop=finite(r['stop']); target=finite(r['target']); atr=finite(r['atr'])
        side=r['side'];stop_candidates=lows if side=='LONG' else highs
        target_candidates=highs if side=='LONG' else lows
        stop_options=sorted([(abs(entry-v),v,ts) for v,ts in stop_candidates if (v<entry if side=='LONG' else v>entry)]) if entry is not None else []
        target_options=sorted([(abs(entry-v),v,ts) for v,ts in target_candidates if (v>entry if side=='LONG' else v<entry)]) if entry is not None else []
        selected_stop_found=stop is None or any(abs(stop-v)<1e-8*max(1,abs(stop)) for _,v,_ in stop_options)
        selected_target_found=target is None or any(abs(target-v)<1e-8*max(1,abs(target)) for _,v,_ in target_options)
        if not selected_stop_found or not selected_target_found:mismatches.append({'coin':coin,'close':r['signal_close_utc'],'stop_found':selected_stop_found,'target_found':selected_target_found})
        stopdist=abs(entry-stop) if entry is not None and stop is not None else None
        cost=(entry*0.0014/stopdist) if stopdist and entry is not None else None
        rr=(abs(target-entry)/stopdist-0.0014*entry/stopdist) if stopdist and target is not None and entry is not None else None
        failures=[]
        if stop is None or target is None:failures.append('MISSING_LEVEL')
        if stopdist is not None and atr is not None and atr>0 and stopdist/atr<0.5:failures.append('STOP_ATR_LT_0_5')
        if cost is not None and cost>0.25:failures.append('COST_R_GT_0_25')
        if rr is not None and rr<2:failures.append('NET_RR_LT_2')
        counters.update(failures)
        # Alternatives are diagnostics only, NEVER used to change PASS/REJECT.
        records.append({'coin':coin,'signal_close_utc':r['signal_close_utc'],'pattern':r['pattern'],'side':side,'original_decision':r['decision'],'original_reason':r['first_reason'],'independent_stop_match':selected_stop_found,'independent_target_match':selected_target_found,'all_independent_failed_checks':';'.join(failures),'stop_atr_recomputed':round(stopdist/atr,6) if stopdist is not None and atr and atr>0 else '', 'cost_r_recomputed':round(cost,6) if cost is not None else '', 'net_rr_recomputed':round(rr,6) if rr is not None else '', 'nearest_alternative_stop':stop_options[0][1] if stop_options else '', 'second_alternative_stop':stop_options[1][1] if len(stop_options)>1 else '', 'nearest_alternative_target':target_options[0][1] if target_options else '', 'second_alternative_target':target_options[1][1] if len(target_options)>1 else ''})
    fields=list(records[0]) if records else []
    with open('qa_scanner_v2_3_p_8_diagnostics.csv','w',newline='') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(records)
    report={'version':'2.3-P.8','mode':'RESEARCH_ONLY_NO_ORDERS','generated_utc':datetime.now(timezone.utc).isoformat(),'snapshot_sha256':digest(raw),'snapshot_file':str(OUT),'baseline_event_count':len(events),'baseline_event_sha256':hashlib.sha256(Path('qa_scanner_v2_3_p_7_events.csv').read_bytes()).hexdigest(),'independent_pivot_mismatch_count':len(mismatches),'independent_pivot_mismatch_examples':mismatches[:20],'independent_failed_checks':dict(counters),'limitations':['Independent 5-bar pivot implementation tests reproducibility, not market significance','Alternative levels descriptive only, never promote REJECT','Costs approximate, funding and fills not verified','Historical data not independent out-of-sample','Frozen snapshot must be reused for exact reruns'],'status':'DIAGNOSTIC_COMPLETE' if events else 'FAIL'}
    Path('qa_scanner_v2_3_p_8_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'events':len(events),'pivot_mismatches':len(mismatches),'snapshot_sha256':report['snapshot_sha256']},indent=2))
    return 0 if events else 1
if __name__=='__main__':
    try:sys.exit(audit())
    except Exception as exc:
        print(f'P.8 failed: {type(exc).__name__}: {exc}',file=sys.stderr);sys.exit(2)
