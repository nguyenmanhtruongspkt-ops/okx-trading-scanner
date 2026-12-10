"""P.6 structural root-cause audit. Read-only, no trading."""
import csv,json,collections,statistics,sys
from pathlib import Path
from datetime import datetime,timezone
SRC=Path('qa_scanner_v2_3_p_4_events.csv')

def f(row,key):
    try:return float(row[key])
    except (ValueError,TypeError,KeyError):return None

def main():
    if not SRC.is_file():
        print('ERROR: qa_scanner_v2_3_p_4_events.csv missing from repository root',file=sys.stderr);return 2
    with SRC.open(newline='',encoding='utf-8-sig') as h:rows=list(csv.DictReader(h))
    required={'coin','pattern','side','decision','reason','entry','stop','target','net_rr_estimate'}
    if not rows or not required.issubset(rows[0]):
        print('ERROR: invalid P.4 events CSV schema or no rows',file=sys.stderr);return 2
    reasons=collections.Counter(r['reason'] for r in rows if r['decision']=='REJECT_STRUCTURAL')
    checks=[];details=[]
    for r in rows:
        entry,stop,target=(f(r,k) for k in ('entry','stop','target'))
        side=r['side'];reason=r['reason'];issue=[]
        if entry is not None and stop is not None:
            if side=='LONG' and stop>=entry or side=='SHORT' and stop<=entry:issue.append('STOP_WRONG_SIDE')
        if entry is not None and target is not None:
            if side=='LONG' and target<=entry or side=='SHORT' and target>=entry:issue.append('TARGET_WRONG_SIDE')
        if entry is not None and stop is not None and target is not None and entry>0:
            stop_pct=abs(entry-stop)/entry*100
            reward_pct=abs(target-entry)/entry*100
            details.append({'coin':r['coin'],'pattern':r['pattern'],'side':side,'decision':r['decision'],'reason':reason,'stop_distance_pct':round(stop_pct,5),'target_distance_pct':round(reward_pct,5),'net_rr_estimate':r['net_rr_estimate'],'audit_flags':';'.join(issue)})
        if issue:checks.append({'coin':r['coin'],'pattern':r['pattern'],'reason':reason,'issues':issue})
    for k in ('STOP_TOO_NARROW','STRUCTURAL_NET_RR_BELOW_2','NO_STRUCTURAL_STOP_OR_TARGET','COST_TOO_HIGH'):
        reasons.setdefault(k,0)
    with Path('qa_scanner_v2_3_p_6_levels.csv').open('w',newline='') as h:
        fields=['coin','pattern','side','decision','reason','stop_distance_pct','target_distance_pct','net_rr_estimate','audit_flags']
        w=csv.DictWriter(h,fields);w.writeheader();w.writerows(details)
    report={'version':'2.3-P.6','mode':'OFFLINE_ROOT_CAUSE_DIAGNOSTIC_NO_ORDERS','generated_utc':datetime.now(timezone.utc).isoformat(),
      'input_events':len(rows),'rejection_reasons_first_trigger':dict(reasons),'complete_price_triplets':len(details),
      'wrong_side_level_flags':checks[:30],'wrong_side_level_count':len(checks),
      'status':'DIAGNOSTIC_COMPLETE_WITH_LIMITATIONS',
      'limitations':['P.4 CSV lacks raw candles, ATR, swing indices and fee components. Cannot distinguish a genuinely narrow stop from a misidentified pivot, nor validate pivot confirmation or alternative swing targets.','Counts show first rejection reason only.','No counterfactual ATR, swing or fee rerun; no optimization.','Previously inspected historical sample, not independent evidence.','No change to frozen scanner, P.1/P.2 or prospective H7 state.'],
      'next_required_evidence':'For full root-cause audit, export closed 1H/4H candles plus pivot indices, ATR, fee/slippage inputs and every filter outcome at signal time.'}
    Path('qa_scanner_v2_3_p_6_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'events':len(rows),'level_triplets':len(details),'wrong_side_flags':len(checks)},indent=2))
    return 0
if __name__=='__main__':sys.exit(main())
