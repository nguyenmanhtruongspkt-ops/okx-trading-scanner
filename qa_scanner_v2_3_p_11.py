"""P.11 read-only source-level precision audit. No orders or changes to scanner."""
import csv,json,sys,inspect,hashlib,ast,math
from pathlib import Path
from datetime import datetime
from decimal import Decimal,localcontext
import scanner_preview_v2_3_p_1 as p1

CANDLES=Path('p8_snapshot.json'); EVENTS=Path('qa_scanner_v2_3_p_7_events.csv')
def val(x):
    try:
        n=float(x);return n if math.isfinite(n) else None
    except (ValueError,TypeError):return None

def main():
    if not CANDLES.exists() or not EVENTS.exists():raise FileNotFoundError('Upload p8_snapshot.json and qa_scanner_v2_3_p_7_events.csv from SAME P.8 artifact')
    snapshot=json.loads(CANDLES.read_text())
    if snapshot.get('schema')!='p8-candles-v1':raise ValueError('Unsupported snapshot schema')
    rows=list(csv.DictReader(EVENTS.open(newline='')))
    if not rows:raise ValueError('Empty P.7 events')
    src=inspect.getsource(p1.evaluate_candidate)
    ast.parse(src)
    source_hash=hashlib.sha256(src.encode()).hexdigest()
    out=[];compared=0;large=0;threshold=0;missing=0
    for r in rows:
        coin=r['coin'];bars=snapshot.get(coin+':1H')
        if not bars:raise ValueError('Missing 1H '+coin)
        close=int(datetime.fromisoformat(r['signal_close_utc']).timestamp()*1000)
        prefix=[x for x in bars if int(x['ts'])+3600000<=close]
        if not prefix:raise ValueError('No candles for event '+r['signal_close_utc'])
        entry=val(r['entry']);side=r['side']
        if entry is None:raise ValueError('Missing entry')
        engine=p1.evaluate_candidate(side,entry,prefix,r['pattern'])
        full=val(engine.get('net_rr_estimate'));stored=val(r['net_rr']);cost=val(engine.get('cost_r'))
        stop=val(r['stop']);target=val(r['target'])
        gross=abs(entry-target)/abs(entry-stop) if stop is not None and target is not None and entry!=stop else None
        # Independent arithmetic at full input precision. Cost_r can be rounded by P.1.
        normalized=(gross-cost)/(1+cost) if gross is not None and cost is not None and cost>=0 else None
        delta=abs(normalized-full) if normalized is not None and full is not None else None
        if delta is not None:
            compared+=1
            if delta>0.002:large+=1
            if (normalized>=2)!=(full>=2):threshold+=1
        else:missing+=1
        out.append({'coin':coin,'signal_close_utc':r['signal_close_utc'],'pattern':r['pattern'],'side':side,'original_decision':r['decision'],'original_first_reason':r['first_reason'],'entry':entry,'stop':stop if stop is not None else '', 'target':target if target is not None else '', 'gross_rr':gross if gross is not None else '', 'engine_cost_r':cost if cost is not None else '', 'engine_net_rr':full if full is not None else '', 'p7_export_net_rr':stored if stored is not None else '', 'independent_rr_from_engine_cost':normalized if normalized is not None else '', 'abs_delta':delta if delta is not None else '', 'threshold_disagreement':normalized is not None and full is not None and (normalized>=2)!=(full>=2)})
    with open('qa_scanner_v2_3_p_11_precision.csv','w',newline='') as f:
        w=csv.DictWriter(f,out[0].keys());w.writeheader();w.writerows(out)
    # Save source excerpt for auditable manual review, no claims about formula equivalence.
    Path('qa_scanner_v2_3_p_11_engine_source.txt').write_text(src)
    report={'version':'2.3-P.11','mode':'OFFLINE_RESEARCH_ONLY_NO_ORDERS','source_sha256':source_hash,'snapshot_sha256':hashlib.sha256(CANDLES.read_bytes()).hexdigest(),'events_sha256':hashlib.sha256(EVENTS.read_bytes()).hexdigest(),'rows':len(rows),'comparable':compared,'missing_comparison':missing,'delta_gt_0_002':large,'threshold_disagreements':threshold,'status':'SOURCE_AUDIT_COMPLETE_REVIEW_REQUIRED' if large or threshold else 'SOURCE_AUDIT_COMPLETE','notes':['Source code copied to artifact for inspection; do not modify engine','A difference may reflect engine rounding or its specific cost model','Comparison uses P.1 returned cost_r and P.1 original RR; not a fully independent cost model','Never promote rejected setups','No funding, fills or liquidation modeling']}
    Path('qa_scanner_v2_3_p_11_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('status','rows','comparable','delta_gt_0_002','threshold_disagreements')},indent=2))
    return 0
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print(f'P.11 error: {type(e).__name__}: {e}',file=sys.stderr);sys.exit(2)
