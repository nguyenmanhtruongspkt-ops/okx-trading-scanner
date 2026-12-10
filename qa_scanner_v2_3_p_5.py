"""P.5 descriptive audit of P.4 events; no strategy parameter changes or orders."""
import csv,json,collections,statistics,sys
from pathlib import Path
from datetime import datetime,timezone
SRC=Path('qa_scanner_v2_3_p_4_events.csv')
REPORT=Path('qa_scanner_v2_3_p_5_report.json')
DETAIL=Path('qa_scanner_v2_3_p_5_diagnostics.csv')

def main():
    if not SRC.exists():
        print('Missing P.4 events CSV. Upload it to repository root or run P.4 first.',file=sys.stderr);return 2
    with SRC.open(newline='',encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    required={'coin','pattern','side','decision','reason','score','net_r_proxy','signal_close_utc'}
    if not rows or not required.issubset(rows[0]):
        print('P.4 events CSV is empty or missing required columns',file=sys.stderr);return 2
    counts=collections.Counter(r['decision'] for r in rows)
    reasons=collections.Counter(r['reason'] for r in rows if r['decision']=='REJECT_STRUCTURAL')
    by_coin=collections.defaultdict(lambda:collections.Counter())
    by_pattern=collections.defaultdict(lambda:collections.Counter())
    for r in rows:
        by_coin[r['coin']][r['decision']]+=1
        by_pattern[r['pattern']][r['decision']]+=1
    passed=[r for r in rows if r['decision']=='PASS_RESEARCH' and r['net_r_proxy'].strip()]
    scores=[(float(r['score']),float(r['net_r_proxy'])) for r in passed if r['score'].strip()]
    # Sensitivity of the DESCRIPTIVE score only, not structural eligibility or PnL.
    # Frozen P.2 score has -20 * cost_r while cost_r < 0.5. Additional 5bps per side
    # of fees/slippage cannot be translated to cost_r without candle-level entry/stop.
    # Report score sensitivity as delta cost_r and preserve original PASS/REJECT.
    shifts=[]
    for delta in (0.0,0.05,0.10):
        if scores:
            shifted=[(max(0,s-20*delta),n) for s,n in scores]
            ordered=sorted(shifted,key=lambda x:-x[0]); top=ordered[:max(1,len(ordered)//3)]
            shifts.append({'additional_cost_r':delta,'mean_top_third_net_r_proxy_unchanged':round(statistics.mean(n for _,n in top),5), 'note':'Ranking score sensitivity only; outcome and eligibility not recalculated'})
    pairs=collections.defaultdict(list)
    for r in passed:pairs[r['signal_close_utc']].append(r)
    multi=sum(len(v)>1 for v in pairs.values())
    summary={'version':'2.3-P.5','generated_utc':datetime.now(timezone.utc).isoformat(),'mode':'DIAGNOSTIC_ONLY_NO_ORDERS',
      'input_rows':len(rows),'decision_counts':dict(counts),'rejection_reasons':dict(reasons),
      'by_coin':{k:dict(v) for k,v in sorted(by_coin.items())},'by_pattern':{k:dict(v) for k,v in sorted(by_pattern.items())},
      'pass_outcomes':len(passed),'pass_mean_net_r_proxy':round(statistics.mean(float(r['net_r_proxy']) for r in passed),5) if passed else None,
      'simultaneous_pass_windows':multi,'score_sensitivity_diagnostic':shifts,
      'status':'INSUFFICIENT_RANKING_EVIDENCE' if multi==0 else 'DESCRIPTIVE_AUDIT_COMPLETE',
      'audit_flags':['P.4 historical data are previously inspected and not independent','Rejection counts reflect FIRST triggered reason, not all failing conditions','CSV does not contain ATR, raw swings, fee/slip breakdown or rejected candidate outcomes; cannot perform genuine swing/fee counterfactuals','Score shift is illustrative, not a calibrated robustness or profit test','No thresholds or ranking weights modified']}
    REPORT.write_text(json.dumps(summary,indent=2)+'\n')
    with DETAIL.open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['dimension','name','count'])
        for k,v in sorted(reasons.items()):w.writerow(['rejection_reason',k,v])
        for k,v in sorted(by_coin.items()):
            for d,n in sorted(v.items()):w.writerow(['coin_'+d,k,n])
        for k,v in sorted(by_pattern.items()):
            for d,n in sorted(v.items()):w.writerow(['pattern_'+d,k,n])
    print(json.dumps({'rows':len(rows),'status':summary['status'],'rejection_reasons':summary['rejection_reasons']},indent=2))
    return 0
if __name__=='__main__':sys.exit(main())
