"""QA.3: fetch genuine closed OKX candles, then run frozen QA.2 replay in isolation."""
import csv,json,os,subprocess,sys,time,urllib.parse,urllib.request
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parent
API='https://www.okx.com/api/v5/market/history-candles'
COINS=('BTC','ETH','BNB','SOL','XRP')
N1=int(os.getenv('QA_H1_BARS','1000'))
N4=int(os.getenv('QA_H4_BARS','400'))
assert 200<=N1<=5000 and 150<=N4<=1500

def page(coin,bar,cursor):
    q={'instId':coin+'-USDT-SWAP','bar':bar,'limit':'100'}
    if cursor is not None:q['after']=str(cursor)
    url=API+'?'+urllib.parse.urlencode(q)
    for attempt in range(4):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'OKX-QA-3-Research'})
            with urllib.request.urlopen(req,timeout=25) as r:response=json.load(r)
            if response.get('code')!='0':raise RuntimeError(response.get('msg',response))
            return response['data']
        except Exception:
            if attempt==3:raise
            time.sleep(1+attempt)

def fetch(coin,bar,n):
    data={};cursor=None
    for _ in range((n+99)//100+5):
        rows=page(coin,bar,cursor)
        if not rows:break
        tslist=[]
        for row in rows:
            ts=int(row[0]);tslist.append(ts)
            if len(row)<9 or row[8]!='1':continue
            o,h,l,c=map(float,row[1:5]);v=float(row[7])
            if not (0<l<=min(o,c)<=max(o,c)<=h):raise ValueError('Bad OHLC')
            data[ts]=dict(ts=ts,o=o,h=h,l=l,c=c,volume=v)
        if not tslist:break
        nxt=min(tslist)
        if cursor is not None and nxt>=cursor:raise RuntimeError('Pagination stalled')
        cursor=nxt
        if len(data)>=n:break
        time.sleep(.15)
    out=sorted(data.values(),key=lambda x:x['ts'])[-n:]
    step={'1H':3600000,'4H':14400000}[bar]
    if len(out)<min(n,150):raise RuntimeError('Insufficient candles')
    for a,b in zip(out,out[1:]):
        if b['ts']-a['ts']!=step:raise RuntimeError(f'Candle gap {a["ts"]} to {b["ts"]}')
    return out

def main():
    folder=ROOT/'qa_history';folder.mkdir(exist_ok=True)
    manifest={'version':'2.3.6-QA.3','retrieved_utc':datetime.now(timezone.utc).isoformat(),'coins':{},'errors':[]}
    for coin in COINS:
        try:
            one=fetch(coin,'1H',N1);four=fetch(coin,'4H',N4)
            for bar,rows in [('1H',one),('4H',four)]:
                with (folder/f'{coin}_{bar}.csv').open('w',newline='') as f:
                    w=csv.DictWriter(f,['ts','o','h','l','c','volume']);w.writeheader();w.writerows(rows)
            manifest['coins'][coin]={'h1':len(one),'h4':len(four),'h1_start':one[0]['ts'],'h1_end':one[-1]['ts'],'h4_start':four[0]['ts'],'h4_end':four[-1]['ts']}
        except Exception as ex:
            manifest['errors'].append(f'{coin}: {type(ex).__name__}: {ex}')
    (ROOT/'qa_data_manifest_v2_3_6_3.json').write_text(json.dumps(manifest,indent=2)+'\n')
    if manifest['errors']:
        print(json.dumps(manifest,indent=2));raise RuntimeError('QA.3 incomplete data; no silent partial success')
    result=subprocess.run([sys.executable,str(ROOT/'qa_v2_3_6_2.py')],cwd=ROOT)
    if result.returncode:raise RuntimeError('QA.2 replay reported failures')
    report=json.loads((ROOT/'qa_report_v2_3_6_2.json').read_text())
    if report['skip'] or report['fail']:
        raise RuntimeError('Real historical replay incomplete')
    if not any('lookahead-prefix' in x['test'] and '0 H7 signals' not in x['detail'] for x in report['checks'] if x['test']!='SYNTHETIC-lookahead-prefix'):
        raise RuntimeError('No real H7 signals observed: look-ahead audit inconclusive')
    print('QA.3 complete: historical replay executed. See report for limitations.')
if __name__=='__main__':main()
