"""Research-only XAU/XAG OKX SWAP scanner, reuses frozen P.1/P.2 logic. No orders."""
import json, time, urllib.request, urllib.parse, datetime, pathlib, traceback
IDS=('XAU-USDT-SWAP','XAG-USDT-SWAP')
BASE='https://www.okx.com'
def api(path, params):
    url=BASE+path+'?'+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'okx-metals-research/1.0'}),timeout=25) as r: data=json.load(r)
    if data.get('code')!='0': raise RuntimeError(f"OKX {data.get('code')}: {data.get('msg')}")
    return data.get('data',[])
def candles(inst,bar,need):
    raw=[];before=None
    for _ in range(12):
        q={'instId':inst,'bar':bar,'limit':'100'}
        if before:q['after']=str(before)
        page=api('/api/v5/market/history-candles',q)
        if not page:break
        raw.extend(page)
        old=min(int(x[0]) for x in page)
        if before is not None and old>=before:break
        before=old
        if len(raw)>=need+20:break
        time.sleep(.15)
    unique={int(x[0]):x for x in raw if len(x)>=9 and x[8]=='1'}
    rows=[]
    for ts,x in sorted(unique.items()):
        o,h,l,c=map(float,x[1:5]);v=float(x[5]);
        if min(o,h,l,c)>0 and l<=min(o,c)<=max(o,c)<=h:
            rows.append(dict(ts=ts,o=o,h=h,l=l,c=c,volume=v))
    if len(rows)<need:raise ValueError(f'{inst} {bar}: only {len(rows)} confirmed candles, need {need}')
    return rows[-need:]
def run():
    from scanner import trend4, patterns
    from scanner_preview_metals_p1 import evaluate_candidate
    from scanner_preview_v2_3_p_2 import rank_candidate
    result={'version':'OKX-METALS-V1-RESEARCH','generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':'RESEARCH_ONLY_NO_ORDERS','rows':[],'errors':[], 'warnings':['P.1 crypto fee/slippage assumptions are provisional for metals; funding, mark price and actual fills excluded.','Ranking and structural pivots have not passed metals-specific QA.','Quantity in P.1 is base asset units, NOT OKX integer contracts; execution eligibility is unverified.']}
    for inst in IDS:
        try:
            specs=[x for x in api('/api/v5/public/instruments',{'instType':'SWAP','instId':inst}) if x.get('instId')==inst]
            if not specs or specs[0].get('state')!='live':raise ValueError('Contract not live')
            spec=specs[0]; h1=candles(inst,'1H',300);h4=candles(inst,'4H',120)
            # Prevent a 4H bar closing after the last confirmed 1H bar from entering trend context.
            cutoff=h1[-1]['ts']+3600000
            h4=[r for r in h4 if r['ts']+4*3600000<=cutoff]
            if len(h4)<60:raise ValueError('Not enough chronologically closed 4H bars')
            trend=trend4(h4)
            found,*_=patterns(h1,trend)
            candidates=[]
            for c in found:
                item=rank_candidate(evaluate_candidate(c['side'],h1[-1]['c'],h1,c['pattern']),trend,0)
                # No execution sizing approval: P.1 base units cannot be treated as integer contract count.
                item['execution_eligibility']='NOT_VERIFIED'
                item['contract_size_base']=spec.get('ctVal')
                candidates.append(item)
            candidates.sort(key=lambda x:(x.get('decision')!='PASS_RESEARCH',-(x.get('ranking_score_descriptive') or 0)))
            status='WAIT' if not candidates else ('PASS_RESEARCH' if any(x.get('decision')=='PASS_RESEARCH' for x in candidates) else 'REJECT_STRUCTURAL')
            result['rows'].append({'instId':inst,'status':status,'trend4':trend,'last_closed_1h_open_ms':h1[-1]['ts'],'last_close':h1[-1]['c'],'h1_count':len(h1),'h4_count':len(h4),'contract':{k:spec.get(k) for k in ('ctVal','ctValCcy','tickSz','lotSz','minSz','settleCcy')},'candidates':candidates})
        except Exception as e:result['errors'].append({'instId':inst,'error':str(e),'traceback':traceback.format_exc(limit=2)})
    pathlib.Path('okx_metals_report.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'rows':[{'instId':r['instId'],'status':r['status'],'candidates':len(r['candidates'])} for r in result['rows']],'errors':result['errors']},indent=2))
    if result['errors'] or len(result['rows'])!=len(IDS):raise RuntimeError('Metals research run incomplete; inspect artifact')
if __name__=='__main__':run()
