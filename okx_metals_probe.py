"""Read-only OKX public instrument/candle availability probe. No trading or credentials."""
import json, datetime, urllib.request, urllib.parse, pathlib, time
BASE='https://www.okx.com'
IDS=['XAU-USDT-SWAP','XAG-USDT-SWAP']
def get(path, params):
    url=BASE+path+'?'+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={'User-Agent':'okx-metals-research-probe/1.0'})
    with urllib.request.urlopen(req,timeout=20) as resp: data=json.load(resp)
    if data.get('code')!='0': raise RuntimeError(f"OKX API code={data.get('code')}: {data.get('msg')}")
    return data.get('data',[])
def main():
    out={'generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':'RESEARCH_ONLY_NO_ORDERS','instruments':[]}
    for inst in IDS:
        r={'requested_instId':inst,'status':'UNVERIFIED','candles':{}}
        try:
            matches=get('/api/v5/public/instruments',{'instType':'SWAP','instId':inst})
            exact=[x for x in matches if x.get('instId')==inst]
            if not exact:
                r['status']='UNAVAILABLE';r['reason']='Exact instrument ID not returned by OKX';out['instruments'].append(r);continue
            x=exact[0]
            r['spec']={k:x.get(k) for k in ('instId','state','ctVal','ctMult','ctValCcy','tickSz','lotSz','minSz','settleCcy','uly','instFamily')}
            r['status']='LISTED' if x.get('state')=='live' else 'NOT_LIVE'
            if r['status']=='LISTED':
                for bar in ('1H','4H'):
                    try:
                        candles=get('/api/v5/market/candles',{'instId':inst,'bar':bar,'limit':'100'})
                        closed=[c for c in candles if len(c)>8 and c[8]=='1']
                        r['candles'][bar]={'returned':len(candles),'confirmed_closed':len(closed),'newest_closed_open_ms':max((int(c[0]) for c in closed),default=None)}
                    except Exception as exc:r['candles'][bar]={'error':str(exc)}
                    time.sleep(0.2)
        except Exception as exc:r['status']='API_ERROR';r['error']=str(exc)
        out['instruments'].append(r)
    pathlib.Path('okx_metals_probe_report.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(out,indent=2))
if __name__=='__main__':main()
