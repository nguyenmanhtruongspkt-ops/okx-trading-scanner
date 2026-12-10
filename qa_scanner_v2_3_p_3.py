"""Offline, read-only decision/ranking audit of frozen v2.3-P.2 source."""
import ast,csv,json,copy,sys
from pathlib import Path
from datetime import datetime,timezone
SOURCE=Path('scanner_preview_v2_3_p_2.py')
OUT=Path('qa_scanner_v2_3_p_3_report.json')
ROWS=Path('qa_scanner_v2_3_p_3_checks.csv')

def load_rank():
    tree=ast.parse(SOURCE.read_text(encoding='utf-8'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='rank_candidate')
    constants=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('MAX_AGE_MIN','PATTERN_CAUTION') for t in n.targets)]
    module=ast.fix_missing_locations(ast.Module(body=constants+[fn],type_ignores=[]))
    scope={};exec(compile(module,str(SOURCE),'exec'),scope)
    return scope['rank_candidate'],scope['MAX_AGE_MIN']

def candidate(rr=2.5,cost=.08,status='STRUCTURAL_PASS_RESEARCH',reason='',side='LONG',pattern='Breakout & Retest'):
    return dict(pattern=pattern,side=side,status=status,reason=reason,net_rr_estimate=rr,cost_r=cost)

def main():
    checks=[]
    def check(name,ok,detail):checks.append(dict(test=name,result='PASS' if ok else 'FAIL',detail=detail))
    try:
        rank,maxage=load_rank()
        a=rank(candidate(rr=3), 'UP',20)
        b=rank(candidate(rr=2.1), 'UP',20)
        c=rank(candidate(rr=3), 'DOWN',20)
        rejected=rank(candidate(rr=99,status='REVIEW_ONLY',reason='STRUCTURAL_NET_RR_BELOW_2'), 'UP',20)
        check('MULTIPLE_PASS_RANKING',a['decision']==b['decision']=='PASS_RESEARCH' and a['ranking_score_descriptive']>b['ranking_score_descriptive'],str((a['ranking_score_descriptive'],b['ranking_score_descriptive'])))
        check('REJECT_NEVER_PROMOTED',rejected['decision']=='REJECT_STRUCTURAL' and rejected['ranking_score_descriptive'] is None,str(rejected['decision']))
        check('TREND_ALIGNMENT',a['ranking_score_descriptive']>c['ranking_score_descriptive'],str((a['ranking_score_descriptive'],c['ranking_score_descriptive'])))
        check('DETERMINISTIC',rank(copy.deepcopy(candidate()),'UP',20)==rank(copy.deepcopy(candidate()),'UP',20),'same inputs produce same output')
        check('STALE_OVERRIDES_PASS',all(rank(candidate(),'UP',age)['decision']=='REJECT_STALE' and rank(candidate(),'UP',age)['ranking_score_descriptive'] is None for age in (-1,maxage+1)),'stale and future timestamps rejected')
        check('AGE_BOUNDARY',rank(candidate(),'UP',maxage)['decision']=='PASS_RESEARCH','boundary accepted')
        check('REASON_AUDIT',rejected['reason']=='STRUCTURAL_NET_RR_BELOW_2' and rejected['trend_alignment']=='ALIGNED' and rejected['pattern_evidence_caution']=='HISTORICAL_MIXED','reason and caution retained')
        check('SCORE_NOT_PROBABILITY',a['score_warning']=='Not probability, expected return or trade approval','warning retained')
        # A deliberately weak or unrecognized status must never become PASS.
        unknown=rank(candidate(status='REVIEW_ONLY',reason='UNRECOGNIZED'),'UP',20)
        check('UNKNOWN_STATUS_WATCH',unknown['decision']=='WATCH_REVIEW' and unknown['ranking_score_descriptive'] is None,unknown['decision'])
    except Exception as e:
        check('QA_RUNTIME',False,f'{type(e).__name__}: {e}')
    report=dict(version='2.3-P.3',mode='OFFLINE_QA_NO_ORDERS',generated_utc=datetime.now(timezone.utc).isoformat(),source=str(SOURCE),checks=checks,summary={k:sum(x['result']==k for x in checks) for k in ('PASS','FAIL')},limitations=['Synthetic decision tests only; no historical ranking or live market validation','No changes to v2.3-P.2 source or prospective state'])
    OUT.write_text(json.dumps(report,indent=2)+'\n')
    with ROWS.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['test','result','detail']);w.writeheader();w.writerows(checks)
    print(json.dumps(report['summary']))
    for x in checks:print(x['result'],x['test'],x['detail'])
    return 1 if report['summary']['FAIL'] else 0
if __name__=='__main__':sys.exit(main())
