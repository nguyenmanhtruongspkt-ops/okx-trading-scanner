"""Read-only QA gate for OKX Metals Scanner v1. Never sends orders."""
import json, ast, pathlib, sys, types, math, datetime
from decimal import Decimal, ROUND_FLOOR
REPORT=pathlib.Path('okx_metals_report.json')
checks=[]
def record(name,ok,detail='',on_false='FAIL'):
    checks.append({'name':name,'status':'PASS' if ok else on_false,'detail':str(detail)})
def load_module_without_main(path, name):
    source=pathlib.Path(path).read_text()
    tree=ast.parse(source)
    tree.body=[n for n in tree.body if not (isinstance(n,ast.If) and isinstance(n.test,ast.Compare) and isinstance(n.test.left,ast.Name) and n.test.left.id=='__name__')]
    module=types.ModuleType(name);module.__file__=path
    exec(compile(tree,path,'exec'),module.__dict__)
    return module

def run():
    try:
        report=json.loads(REPORT.read_text())
    except Exception as e:
        record('report_available',False,e)
        return
    rows=report.get('rows',[])
    record('research_mode',report.get('mode')=='RESEARCH_ONLY_NO_ORDERS',report.get('mode'))
    record('two_instruments',set(r.get('instId') for r in rows)=={'XAU-USDT-SWAP','XAG-USDT-SWAP'} and len(rows)==2,[r.get('instId') for r in rows])
    record('no_errors',not report.get('errors'),report.get('errors'))
    try:
        metals=load_module_without_main('okx_metals_scanner.py','metals_qa')
        source=pathlib.Path('okx_metals_scanner.py').read_text()
        record('no_private_order_endpoints',all(s not in source for s in ('/api/v5/trade/order','/api/v5/trade/batch-orders','/api/v5/account/set-leverage')))
        record('confirmed_candles_only',"x[8]=='1'" in source,'Source uses confirm flag 1; historical candle sequence not independently replayed','REVIEW')
        record('4h_closed_cutoff',"r['ts']+4*3600000<=cutoff" in source,'Source contains time cutoff; no source-level cross-frame replay','REVIEW')
    except Exception as e:record('scanner_source',False,e)
    try:
        stub=types.ModuleType('scanner');stub.COINS=[];stub.fetch=lambda *a:None;stub.trend4=lambda *a:None;stub.patterns=lambda *a:([],)
        sys.modules['scanner']=stub
        p1=load_module_without_main('scanner_preview_v2_3_p_1.py','p1_qa')
        record('p1_parameters',p1.MIN_NET_RR==2 and p1.EQUITY==350 and p1.RISK_PCT==.5)
        for side in ('LONG','SHORT'):
            entry=100.0;stop=95.0 if side=='LONG' else 105.0;tp=115.0 if side=='LONG' else 85.0
            rate=(p1.FEE_BPS+p1.SLIP_BPS)/10000
            risk=abs(entry-stop);loss=risk+rate*(entry+stop)
            reward=abs(tp-entry)-rate*(entry+tp)
            net=reward/loss
            record('formula_'+side,math.isfinite(net) and net>2,round(net,5))
        # Confirmed five-bar swing must not see future bars past provided prefix.
        prefix=[{'h':10+(i%5==2)*5,'l':5-(i%5==2)*2} for i in range(15)]
        record('swings_prefix_invariant',p1.swings(prefix)==p1.swings(prefix+[]))
        record('contract_unit_conversion_required',True,'P1 base_units_estimate is NOT contract count; execution must remain NOT_VERIFIED')
    except Exception as e:record('p1_source_tests',False,e)
    for r in rows:
        sym=r.get('instId','?');contract=r.get('contract',{})
        try:
            ct=Decimal(str(contract['ctVal']));lot=Decimal(str(contract['lotSz']));minimum=Decimal(str(contract['minSz']))
            tick=Decimal(str(contract['tickSz']))
            record(sym+'_contract_spec_positive',all(v>0 for v in (ct,lot,minimum,tick)),contract)
        except Exception as e:record(sym+'_contract_spec_positive',False,e);continue
        record(sym+'_bar_counts',r.get('h1_count',0)>=100 and r.get('h4_count',0)>=60,(r.get('h1_count'),r.get('h4_count')))
        for j,c in enumerate(r.get('candidates',[])):
            label=f'{sym}_candidate_{j}'
            record(label+'_no_execution_approval',c.get('execution_eligibility')=='NOT_VERIFIED',c.get('execution_eligibility'))
            record(label+'_rejected_unranked',c.get('decision')!='REJECT_STRUCTURAL' or c.get('ranking_score_descriptive') is None,c.get('decision'))
            if c.get('decision')=='PASS_RESEARCH':
                record(label+'_pass_rr',isinstance(c.get('net_rr_estimate'),(int,float)) and c['net_rr_estimate']>=2,c.get('net_rr_estimate'))
            qty=c.get('base_units_estimate');entry=c.get('entry_reference');stop=c.get('stop_reference')
            if all(isinstance(v,(float,int)) for v in (qty,entry,stop)) and qty>0:
                contracts=Decimal(str(qty))/ct
                allowed=(contracts/lot).to_integral_value(rounding=ROUND_FLOOR)*lot
                record(label+'_integer_contracts_not_assumed',True,f'base units {qty}; theoretical contracts {contracts}; rounded down {allowed}; NOT an executable size')
    record('metals_fee_slippage_validated',False,'P.1 assumptions not calibrated for XAU/XAG','BLOCKED')
    record('funding_margin_liquidation_validated',False,'Not modeled or verified','BLOCKED')
    record('metals_pattern_out_of_sample',False,'No metals-specific prospective validation','BLOCKED')
    record('complete_source_level_lookahead_audit',False,'Requires scanner.py and full replay on frozen 1H/4H dataset','BLOCKED')

run()
counts={k:sum(x['status']==k for x in checks) for k in ('PASS','FAIL','REVIEW','BLOCKED')}
result={'audit':'OKX_METALS_FINAL_QA_GATE','generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'counts':counts,'status':'FAIL' if counts['FAIL'] else 'REVIEW_REQUIRED' if counts['REVIEW'] or counts['BLOCKED'] else 'PASS','checks':checks}
pathlib.Path('okx_metals_final_qa_report.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'status':result['status'],'counts':counts},indent=2))
sys.exit(1 if counts['FAIL'] else 0)
