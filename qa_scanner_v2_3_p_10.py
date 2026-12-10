"""P.10 offline financial model verification. No orders or strategy mutation."""
import csv,json,math,sys,collections
from decimal import Decimal, getcontext
from pathlib import Path
getcontext().prec=32
INPUT=Path('qa_scanner_v2_3_p_9_reconciliation.csv')

def d(s):
    if s is None or str(s).strip()=='':return None
    try:
        x=Decimal(str(s));return x if x.is_finite() else None
    except Exception:return None

def net_rr(gross,cost):
    """Normalized to all-in risk: (gross reward - round-trip costs)/(price risk + round-trip costs)."""
    if gross is None or cost is None or cost<0 or gross<0:return None
    return (gross-cost)/(Decimal(1)+cost)

def tests():
    cases=[('zero_cost',Decimal(2),Decimal(0),Decimal(2)),('exact_boundary',Decimal('2.3'),Decimal('.1'),Decimal(2)),('below_boundary',Decimal('2.299'),Decimal('.1'),None),('above_boundary',Decimal('2.301'),Decimal('.1'),None),('high_cost',Decimal(3),Decimal(1),Decimal(1)),('zero_reward',Decimal(0),Decimal('.1'),-Decimal(1)/Decimal(11))]
    out=[]
    for name,g,c,expected in cases:
        v=net_rr(g,c);ok=v is not None and (expected is None or abs(v-expected)<Decimal('0.0000001'))
        if name=='below_boundary':ok=ok and v<2
        if name=='above_boundary':ok=ok and v>2
        out.append({'case':name,'pass':ok,'net_rr':str(v)})
    out.append({'case':'negative_cost_rejected','pass':net_rr(Decimal(2),Decimal(-1)) is None,'net_rr':''})
    out.append({'case':'missing_input_rejected','pass':net_rr(None,Decimal('.1')) is None,'net_rr':''})
    return out

def main():
    if not INPUT.exists():raise FileNotFoundError('Upload P.9 reconciliation CSV to repository root')
    rows=list(csv.DictReader(INPUT.open(newline='')))
    if not rows:raise ValueError('Empty P.9 CSV')
    audits=[];counts=collections.Counter();deltas=[];threshold=[]
    for r in rows:
        gross=d(r['gross_rr']);cost=d(r['engine_cost_r']);engine=d(r['engine_net_rr']);p8=d(r['p8_approx_net_rr'])
        independent=net_rr(gross,cost)
        delta=abs(independent-engine) if independent is not None and engine is not None else None
        if delta is not None:
            counts['comparable']+=1;deltas.append(delta)
            if delta>Decimal('.002'):counts['engine_discrepancies_gt_0_002']+=1
        if independent is not None and p8 is not None and (independent>=2)!=(p8>=2):
            threshold.append({'coin':r['coin'],'utc':r['signal_close_utc'],'pattern':r['pattern'],'engine_original_decision':r['original_decision']})
        audits.append({'coin':r['coin'],'signal_close_utc':r['signal_close_utc'],'pattern':r['pattern'],'side':r['side'],'original_decision':r['original_decision'],'gross_rr':r['gross_rr'],'engine_cost_r':r['engine_cost_r'],'engine_net_rr':r['engine_net_rr'],'independent_normalized_net_rr':str(independent) if independent is not None else '', 'abs_delta':str(delta) if delta is not None else '', 'p8_approx_rr':r['p8_approx_net_rr'],'p8_threshold_disagreement':independent is not None and p8 is not None and (independent>=2)!=(p8>=2)})
    with open('qa_scanner_v2_3_p_10_regression.csv','w',newline='') as f:
        w=csv.DictWriter(f,audits[0]);w.writeheader();w.writerows(audits)
    boundary=tests()
    report={'version':'2.3-P.10','mode':'OFFLINE_RESEARCH_ONLY_NO_ORDERS','rows':len(rows),'comparable_rows':counts['comparable'],'engine_discrepancies_gt_0_002':counts['engine_discrepancies_gt_0_002'],'max_abs_delta':str(max(deltas)) if deltas else None,'hypothetical_p8_threshold_disagreements':len(threshold),'threshold_examples':threshold[:20],'boundary_tests':boundary,'model':'net_R=(gross_R-cost_R)/(1+cost_R); cost_R taken from P.1 engine','status':'QA_PASS' if all(x['pass'] for x in boundary) and counts['engine_discrepancies_gt_0_002']==0 and counts['comparable']>0 else 'REVIEW_REQUIRED','limitations':['Formula is a hypothesized normalized all-in-risk model; reconcile against P.1 source before treating as canonical','Only rows with engine cost and RR can be compared','No change to historical PASS/REJECT','Funding, fills, liquidation, contract precision not verified']}
    Path('qa_scanner_v2_3_p_10_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('status','rows','comparable_rows','engine_discrepancies_gt_0_002','hypothetical_p8_threshold_disagreements')},indent=2))
    return 0 if report['status']=='QA_PASS' else 1
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print(f'P.10 error: {type(e).__name__}: {e}',file=sys.stderr);sys.exit(2)
