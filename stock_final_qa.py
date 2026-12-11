import json,sys,datetime,math,pathlib
from zoneinfo import ZoneInfo
p=pathlib.Path(sys.argv[1] if len(sys.argv)>1 else 'stock_scanner_p2_report.json')
checks=[]
def check(name,ok,detail='',severity='FAIL'):
 checks.append(dict(check=name,status='PASS' if ok else severity,detail=str(detail)))
try:
 d=json.loads(p.read_text())
except Exception as e:
 print('Cannot read report:',e);sys.exit(2)
expected={'NVDA','INTC','GOOGL','TSLA'}
rows=d.get('rows',[]); tickers=[r.get('ticker') for r in rows]
check('exact_universe',len(rows)==4 and set(tickers)==expected and len(set(tickers))==4,tickers)
check('research_only',d.get('mode')=='RESEARCH_ONLY_NO_ORDERS',d.get('mode'))
check('no_reported_errors',not d.get('errors'),d.get('errors'))
check('regular_session',d.get('market')=='US_REGULAR_SESSION',d.get('market'))
now=datetime.datetime.fromisoformat(d['generated_utc'].replace('Z','+00:00'))
for r in rows:
 t=r.get('ticker','?'); bars=r.get('hourly_bars',0); synth=r.get('synthetic_4h_bars',0)
 check(t+'_history',bars>=60 and synth>=60,f'1h={bars}; synthetic4h={synth}')
 try:
  last=datetime.datetime.fromisoformat(r['last_bar_open_utc'].replace('Z','+00:00'))
  age=(now-last).total_seconds()/3600
  check(t+'_data_freshness',0<=age<=36,f'last_bar_open={last.isoformat()}, age_hours={age:.1f}; weekend/holiday needs calendar-aware review','REVIEW')
 except Exception as e:check(t+'_data_freshness',False,e)
 status=r.get('status'); candidates=r.get('candidates',[])
 check(t+'_status',status in {'WAIT','REJECT_STRUCTURAL','PASS_RESEARCH'},status)
 if status=='WAIT':check(t+'_wait_no_candidates',not candidates,len(candidates))
 for i,c in enumerate(candidates):
  label=f'{t}_{i}'
  decision=c.get('decision'); rr=c.get('net_rr_estimate')
  check(label+'_reject_not_ranked',decision!='REJECT_STRUCTURAL' or c.get('ranking_score_descriptive') is None,decision)
  if decision=='PASS_RESEARCH':
   check(label+'_pass_rr',isinstance(rr,(int,float)) and math.isfinite(rr) and rr>=2,rr)
   check(label+'_pass_ranked',isinstance(c.get('ranking_score_descriptive'),(int,float)),c.get('ranking_score_descriptive'),'REVIEW')
  for key in ('entry_reference','stop_reference','tp_structural_reference'):
   if key in c:check(label+'_'+key, isinstance(c[key],(int,float)) and math.isfinite(c[key]) and c[key]>0,c[key])
  if all(isinstance(c.get(k),(int,float)) for k in ('entry_reference','stop_reference','tp_structural_reference')):
   e,s,tp=(c[k] for k in ('entry_reference','stop_reference','tp_structural_reference'))
   side=c.get('side');valid=(s<e<tp if side=='LONG' else tp<e<s if side=='SHORT' else False)
   check(label+'_geometry',valid,f'{side}: stop={s}, entry={e}, target={tp}')
check('stock_cost_model_validated',False,'Crypto fee/slippage assumptions are provisional; requires stock-specific broker data','BLOCKED')
check('stock_4h_semantics_validated',False,'Synthetic 4H bars are nonstandard; source-level calendar/session QA required','BLOCKED')
check('stock_pattern_validation',False,'Independent historical and prospective stock tests not supplied','BLOCKED')
summary={s:sum(x['status']==s for x in checks) for s in ('PASS','FAIL','REVIEW','BLOCKED')}
out={'audit':'US_STOCK_FINAL_QA_GATE','source_report':str(p),'summary':summary,'checks':checks,'decision':'FAIL' if summary['FAIL'] else 'REVIEW_REQUIRED' if summary['REVIEW'] or summary['BLOCKED'] else 'PASS'}
pathlib.Path('stock_final_qa_result.json').write_text(json.dumps(out,indent=2))
print(json.dumps({'decision':out['decision'],'summary':summary},indent=2))
sys.exit(1 if summary['FAIL'] else 0)
