"""Read-only frozen historical replay of XAU/XAG research scanner. No orders."""
import json,hashlib,pathlib,datetime,math,sys
from okx_metals_scanner import api,candles,IDS
from scanner import trend4,patterns
from scanner_preview_v2_3_p_1 import evaluate_candidate
from scanner_preview_v2_3_p_2 import rank_candidate
ROOT=pathlib.Path('.')
SNAP=ROOT/'okx_metals_frozen_snapshot.json'
REPORT=ROOT/'okx_metals_frozen_replay_report.json'
HOUR=3600000

def capture():
    data={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':'RESEARCH_ONLY_NO_ORDERS','instruments':{}}
    for inst in IDS:
        specs=[x for x in api('/api/v5/public/instruments',{'instType':'SWAP','instId':inst}) if x.get('instId')==inst and x.get('state')=='live']
        if not specs:raise ValueError(f'{inst} not live')
        h1=candles(inst,'1H',300);h4=candles(inst,'4H',120)
        data['instruments'][inst]={'h1':h1,'h4':h4,'spec':{k:specs[0].get(k) for k in ('ctVal','tickSz','lotSz','minSz','ctValCcy')}}
    SNAP.write_text(json.dumps(data,sort_keys=True,indent=2)+'\n')
    return data

def checks(rows,step,label):
    if len(rows)<65:raise ValueError(f'{label} insufficient rows')
    times=[r['ts'] for r in rows]
    if times!=sorted(set(times)):raise ValueError(f'{label} unordered/duplicate timestamps')
    for r in rows:
        o,h,l,c=[float(r[k]) for k in ('o','h','l','c')]
        if not all(math.isfinite(x) for x in (o,h,l,c)) or not (0<l<=min(o,c)<=max(o,c)<=h):raise ValueError(f'{label} invalid OHLC')
    # Gaps are reported, not automatically a failure (maintenance/outages may exist).
    gaps=[(times[i-1],times[i]) for i in range(1,len(times)) if times[i]-times[i-1]!=step]
    return gaps

def evaluate(h1,h4):
    cutoff=h1[-1]['ts']+HOUR
    eligible=[r for r in h4 if r['ts']+4*HOUR<=cutoff]
    if len(eligible)<65:return None
    trend=trend4(eligible)
    found,*_=patterns(h1,trend)
    candidates=[]
    for c in found:
        p=rank_candidate(evaluate_candidate(c['side'],h1[-1]['c'],h1,c['pattern']),trend,0)
        candidates.append({'pattern':c['pattern'],'side':c['side'],'decision':p.get('decision'),'reason':p.get('reason'),'entry':p.get('entry_reference'),'stop':p.get('stop_reference'),'target':p.get('tp_structural_reference'),'net_rr':p.get('net_rr_estimate'),'rank':p.get('ranking_score_descriptive')})
    return {'ts':h1[-1]['ts'],'trend':trend,'candidates':candidates}

def run(data):
    checks_out=[];samples=[]
    def add(name,ok,detail=''):
        checks_out.append({'check':name,'status':'PASS' if ok else 'FAIL','detail':str(detail)})
    for inst,entry in data['instruments'].items():
        h1=entry['h1'];h4=entry['h4']
        try:
            gaps1=checks(h1,HOUR,inst+' 1H');gaps4=checks(h4,4*HOUR,inst+' 4H')
            add(inst+' integrity',True,f'1H gaps={len(gaps1)}; 4H gaps={len(gaps4)}')
            for end in range(80,len(h1)+1):
                prefix=h1[:end]
                # Replay from frozen data, each evaluation only sees its historical prefix.
                a=evaluate(prefix,h4)
                if a is None:continue
                b=evaluate(list(prefix),list(h4))
                add(inst+' deterministic '+str(end),a==b) if a!=b else None
                for c in a['candidates']:
                    if c['decision']=='REJECT_STRUCTURAL' and c['rank'] is not None:add(inst+' rejected ranked',False,c)
                    if c['decision']=='PASS_RESEARCH' and (not isinstance(c['net_rr'],(float,int)) or c['net_rr']<2):add(inst+' pass below 2R',False,c)
                samples.append({'instId':inst,**a})
            add(inst+' replay completed',True,f'evaluations={sum(s["instId"]==inst for s in samples)}')
        except Exception as e:add(inst+' replay',False,e)
    # Replay detects consistency and obvious unsafe classification, not market profitability or independent formula correctness.
    counts={k:sum(x['status']==k for x in checks_out) for k in ('PASS','FAIL')}
    report={'status':'FAIL' if counts['FAIL'] else 'REVIEW_REQUIRED','counts':counts,'snapshot_sha256':hashlib.sha256(SNAP.read_bytes()).hexdigest(),'samples':len(samples),'checks':checks_out,'limitations':['Replay uses the existing P.1/P.2 implementation; not an independent financial oracle.','No contract-level risk, fees, funding or liquidation approval.','Historical replay is not prospective strategy validation.']}
    REPORT.write_text(json.dumps(report,indent=2)+'\n')
    (ROOT/'okx_metals_frozen_replay_events.json').write_text(json.dumps(samples,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'counts':counts,'samples':len(samples)},indent=2))
    return bool(counts['FAIL'])
if __name__=='__main__':
    if '--capture' in sys.argv or not SNAP.exists():capture()
    failed=run(json.loads(SNAP.read_text()))
    sys.exit(1 if failed else 0)
