"""Read-only OKX equity-linked perpetual research scanner. No order endpoints."""
import json,datetime,urllib.parse,urllib.request,time,pathlib,os
BASE='https://www.okx.com'
BASES=('TSM','ASML','NVDA')

def get(path,params):
    url=BASE+path+'?'+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'okx-equity-research/1.0'}),timeout=25) as r:d=json.load(r)
    if d.get('code')!='0':raise RuntimeError(f"OKX {d.get('code')}: {d.get('msg')}")
    return d.get('data',[])

def fetch(inst,bar,limit=100):
    data=get('/api/v5/market/candles',{'instId':inst,'bar':bar,'limit':limit})
    rows=[]
    for x in data:
        if len(x)<9 or x[8]!='1':continue
        o,h,l,c=map(float,x[1:5])
        if 0<l<=min(o,c)<=max(o,c)<=h:
            rows.append({'ts':int(x[0]),'o':o,'h':h,'l':l,'c':c,'volume':float(x[5])})
    rows.sort(key=lambda r:r['ts'])
    if len(rows)<65:raise ValueError(f'Insufficient completed {bar} candles: {len(rows)}')
    return rows

def main():
    from scanner import trend4,patterns
    from scanner_preview_equity_p1.py import evaluate_candidate
    from scanner_preview_v2_3_p_2 import rank_candidate
    all_swaps=get('/api/v5/public/instruments',{'instType':'SWAP'})
    report={'version':'OKX-EQUITY-PERPS-V1','generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':'RESEARCH_ONLY_NO_ORDERS','rows':[],'errors':[],
        'warnings':['Only exact USDT-settled perpetual instruments are considered','P.1/P.2 crypto cost and risk rules are provisional for equity-linked contracts','Funding, margin, contract precision, trading session, underlying price tracking and liquidation unverified','No order placement']}
    for base in BASES:
        inst=f'{base}-USDT-SWAP'
        r={'requested':inst,'status':'UNAVAILABLE','candidates':[]}
        try:
            matches=[x for x in all_swaps if x.get('instId')==inst]
            if not matches:
                r['reason']='Exact contract not listed by OKX public instruments API';report['rows'].append(r);continue
            spec=matches[0]
            r['contract']={k:spec.get(k) for k in ('state','ctVal','ctValCcy','tickSz','lotSz','minSz','settleCcy')}
            if spec.get('state')!='live':
                r['status']='NOT_LIVE';report['rows'].append(r);continue
            h1=fetch(inst,'1H');h4=fetch(inst,'4H')
            cutoff=h1[-1]['ts']+3600000
            eligible=[x for x in h4 if x['ts']+14400000<=cutoff]
            if len(eligible)<60:raise ValueError('Insufficient closed 4H candles')
            trend=trend4(eligible);found,*_=patterns(h1,trend)
            r.update(status='WAIT',trend4=trend,last_close=h1[-1]['c'],last_1h_open_ms=h1[-1]['ts'],h1_count=len(h1),h4_count=len(eligible))
            for c in found:
                p=rank_candidate(evaluate_candidate(c['side'],h1[-1]['c'],h1,c['pattern']),trend,0)
                p['execution_eligibility']='NOT_VERIFIED'
                r['candidates'].append(p)
            if r['candidates']:
                r['status']='PASS_RESEARCH' if any(c['decision']=='PASS_RESEARCH' for c in r['candidates']) else 'REJECT_STRUCTURAL'
        except Exception as e:
            r['status']='DATA_ERROR';r['reason']=str(e);report['errors'].append({'instId':inst,'error':str(e)})
        report['rows'].append(r)
    pathlib.Path('okx_equity_perps_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'rows':[{'requested':r['requested'],'status':r['status'],'candidates':len(r['candidates'])} for r in report['rows']],'errors':report['errors']},indent=2))
    if report['errors']:raise RuntimeError('Data errors; inspect artifact')
if __name__=='__main__':main()
