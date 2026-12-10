"""P.9 read-only reconciliation. Requires frozen P.8 snapshot and original P.1 module."""
import csv,json,math,hashlib,sys,collections
from pathlib import Path
from datetime import datetime,timezone
from scanner_preview_v2_3_p_1 import evaluate_candidate,FEE_BPS,SLIP_BPS
import qa_scanner_v2_3_p_7 as p7

def num(x):
    try:
        v=float(x);return v if math.isfinite(v) else None
    except (ValueError,TypeError):return None

def run():
    snap=Path('p8_snapshot.json')
    if not snap.exists():raise FileNotFoundError('p8_snapshot.json missing: download from P.8 artifact and upload to repository root')
    data=json.loads(snap.read_text()); assert data.get('schema')=='p8-candles-v1'
    bars={k:v for k,v in data.items() if k!='schema'}
    for coin in p7.COINS:
        if f'{coin}:1H' not in bars:raise ValueError('Missing 1H '+coin)
    rows=list(csv.DictReader(open('qa_scanner_v2_3_p_7_events.csv',newline='')))
    if not rows:raise ValueError('P.7 events missing or empty')
    out=[];mismatch=[];rr_diffs=[];changes=[]
    for r in rows:
        coin=r['coin'];ts=int(datetime.fromisoformat(r['signal_close_utc']).timestamp()*1000)
        prefix=[x for x in bars[f'{coin}:1H'] if int(x['ts'])+3600000<=ts]
        if not prefix:raise ValueError('No candles for '+coin+' '+r['signal_close_utc'])
        entry=num(r['entry']);stop=num(r['stop']);target=num(r['target'])
        # Exact P.7 pivot window and separate P.8 implementation with same boundaries.
        hi,lo=p7.pivots(prefix)
        wh=prefix[-70:-1];hi2=[];lo2=[]
        for j in range(2,len(wh)-2):
            v=wh[j];region=wh[j-2:j+3]
            if sum(z['h']>=v['h'] for z in region)==1:hi2.append((v['h'],v['ts']))
            if sum(z['l']<=v['l'] for z in region)==1:lo2.append((v['l'],v['ts']))
        side=r['side'];orig_stops=lo if side=='LONG' else hi;orig_targets=hi if side=='LONG' else lo
        stop_pool=[x for x in orig_stops if (x[0]<entry if side=='LONG' else x[0]>entry)]
        target_pool=[x for x in orig_targets if (x[0]>entry if side=='LONG' else x[0]<entry)]
        selected_stop=(max(stop_pool,key=lambda x:x[0]) if side=='LONG' else min(stop_pool,key=lambda x:x[0])) if stop_pool else None
        selected_target=(min(target_pool,key=lambda x:x[0]) if side=='LONG' else max(target_pool,key=lambda x:x[0])) if target_pool else None
        def same(a,b):return a is None and b is None or a is not None and b is not None and abs(a-b)<1e-8*max(1,abs(a))
        stop_match=same(stop,selected_stop[0] if selected_stop else None)
        target_match=same(target,selected_target[0] if selected_target else None)
        if not stop_match or not target_match:mismatch.append((coin,r['signal_close_utc'],r['pattern']))
        engine=evaluate_candidate(side,entry,prefix,r['pattern'])
        engine_rr=num(engine.get('net_rr_estimate'));engine_cost=num(engine.get('cost_r'))
        risk=abs(entry-stop) if stop is not None else None
        gross=abs(entry-target)/risk if target is not None and risk and risk>0 else None
        # P.8's deliberately simplified formula is only a comparator.
        p8_rr=(gross-entry*0.0014/risk) if gross is not None else None
        p7_rr=num(r['net_rr'])
        if engine_rr is not None and p8_rr is not None and abs(engine_rr-p8_rr)>0.02:
            rr_diffs.append((coin,r['signal_close_utc'],engine_rr,p8_rr))
        # No candidate is promoted: only hypothetical threshold discrepancy.
        threshold_disagreement=(engine_rr is not None and p8_rr is not None and (engine_rr>=2)!=(p8_rr>=2))
        if threshold_disagreement:changes.append((coin,r['signal_close_utc'],r['pattern']))
        out.append({'coin':coin,'signal_close_utc':r['signal_close_utc'],'pattern':r['pattern'],'side':side,'original_decision':r['decision'],'pivot_stop_reconciled':stop_match,'pivot_target_reconciled':target_match,'p7_net_rr':p7_rr,'engine_net_rr':engine_rr,'p8_approx_net_rr':p8_rr,'gross_rr':gross,'engine_cost_r':engine_cost,'p8_threshold_disagreement':threshold_disagreement,'stop_pivot_ts':r['stop_pivot_ts'],'target_pivot_ts':r['target_pivot_ts'],'window_start_ts':wh[0]['ts'] if wh else '', 'window_end_ts':wh[-1]['ts'] if wh else ''})
    with open('qa_scanner_v2_3_p_9_reconciliation.csv','w',newline='') as f:
        w=csv.DictWriter(f,out[0].keys());w.writeheader();w.writerows(out)
    report={'version':'2.3-P.9','mode':'RESEARCH_ONLY_NO_ORDERS','snapshot_sha256':hashlib.sha256(snap.read_bytes()).hexdigest(),'events':len(rows),'pivot_selection_mismatches':len(mismatch),'pivot_mismatch_examples':mismatch[:20],'engine_vs_p8_rr_differences_gt_0_02':len(rr_diffs),'rr_difference_examples':rr_diffs[:20],'hypothetical_rr_threshold_disagreements':len(changes),'threshold_examples':changes[:20],'fee_bps_per_side':FEE_BPS,'slip_bps_per_side':SLIP_BPS,'status':'RECONCILIATION_COMPLETE' if not mismatch else 'REVIEW_PIVOT_MISMATCH','limitations':['P.8 approximate RR is not an engine replacement','No REJECT to PASS promotion','P.7 and P.8 may have different pivot-window boundaries','Requires the same frozen snapshot and event CSV','No real fills or funding']}
    Path('qa_scanner_v2_3_p_9_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('status','events','pivot_selection_mismatches','engine_vs_p8_rr_differences_gt_0_02','hypothetical_rr_threshold_disagreements')},indent=2))
    return 0
if __name__=='__main__':
    try:sys.exit(run())
    except Exception as e:print(f'P.9 error: {type(e).__name__}: {e}',file=sys.stderr);sys.exit(2)
