"""v2.3.6 prospective H7 paper event study. No orders, no retrospective signal creation."""
import csv, hashlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from scanner import COINS, fetch, patterns, trend4

STATE=Path('prospective_state_v2_3_6.json')
EVENTS=Path('prospective_events_v2_3_6.csv')
REPORT=Path('prospective_report_v2_3_6.json')
HOUR=3600000
FEE_BPS=5.0
SLIP_BPS=2.0
MIN_STOP_ATR=.5
MAX_COST_R=.25
HORIZON=6
FIELDS=['id','coin','signal_close_ms','signal_utc','trend','entry_open_ms','entry_proxy','stop_proxy','target_proxy','exit_close_ms','exit_proxy','outcome','gross_r','cost_r','net_r','hold_bars','status']

def utc(ms): return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat()
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def atr(rows):
    if len(rows)<15:return None
    tr=[]
    for i in range(len(rows)-14,len(rows)):
        x=rows[i];p=rows[i-1]['c'];tr.append(max(x['h']-x['l'],abs(x['h']-p),abs(x['l']-p)))
    return sum(tr)/14

def process(state, market, now_ms):
    events=state['events']; warnings=[]
    for coin,(h1,h4) in market.items():
        if not h1 or not h4:continue
        if any(h1[i]['ts']-h1[i-1]['ts']!=HOUR for i in range(1,len(h1))):
            warnings.append(f'{coin}: 1H candle gap; skipped');continue
        # Progress existing events using only candles that have CLOSED at this invocation.
        for e in events:
            if e['coin']!=coin or e['status'] not in ('AWAIT_ENTRY','ACTIVE'):continue
            bars=[b for b in h1 if b['ts']>=e['signal_close_ms'] and b['ts']+HOUR<=now_ms]
            if not bars:continue
            if e['status']=='AWAIT_ENTRY':
                first=next((b for b in bars if b['ts']==e['signal_close_ms']),None)
                if first is None:
                    e['status']='DATA_GAP';warnings.append(f'{coin}: missing first entry bar');continue
                entry=first['o'];risk=e['stop_proxy']-entry
                cost=(FEE_BPS+SLIP_BPS)/10000*(entry+entry)
                if risk<=0 or risk<e['atr_at_signal']*MIN_STOP_ATR or cost/risk>MAX_COST_R:
                    e['status']='FILTERED_AT_ENTRY';continue
                e.update(entry_open_ms=first['ts'],entry_proxy=entry,target_proxy=entry-2*risk,status='ACTIVE')
            risk=e['stop_proxy']-e['entry_proxy']
            for b in bars:
                if b['ts']<e['entry_open_ms']+e.get('hold_bars',0)*HOUR:continue
                if b['ts']>=e['entry_open_ms']+HORIZON*HOUR:break
                # Skip previously evaluated candles using next_bar_ms cursor.
                if b['ts']<e.get('next_bar_ms',e['entry_open_ms']):continue
                if b['ts']!=e.get('next_bar_ms',e['entry_open_ms']):
                    e['status']='DATA_GAP';warnings.append(f'{coin}: event candle gap');break
                stop=b['h']>=e['stop_proxy'];target=b['l']<=e['target_proxy']
                n=(b['ts']-e['entry_open_ms'])//HOUR+1
                e['hold_bars']=n;e['next_bar_ms']=b['ts']+HOUR
                if stop:outcome='STOP_FIRST';price=e['stop_proxy']
                elif target:outcome='TARGET_FIRST';price=e['target_proxy']
                elif n>=HORIZON:outcome='TIME_EXIT';price=b['c']
                else:continue
                cost=(FEE_BPS+SLIP_BPS)/10000*(e['entry_proxy']+price)/risk
                gross=(e['entry_proxy']-price)/risk
                e.update(outcome=outcome,exit_proxy=price,exit_close_ms=b['ts']+HOUR,
                         gross_r=round(gross,6),cost_r=round(cost,6),net_r=round(gross-cost,6),status='CLOSED')
                break
        latest=h1[-1];close_ms=latest['ts']+HOUR
        if close_ms<=state['freeze_ms'] or close_ms>now_ms or now_ms-close_ms>2*HOUR:
            warnings.append(f'{coin}: no fresh eligible candle');continue
        if close_ms<=state['last_seen'].get(coin,0):continue
        state['last_seen'][coin]=close_ms
        if any(e['coin']==coin and e['status'] in ('AWAIT_ENTRY','ACTIVE') for e in events):continue
        eligible=[b for b in h4 if b['ts']+4*HOUR<=close_ms]
        if len(eligible)<60:continue
        trend=trend4(eligible)
        candidates,_,_,_,_=patterns(h1,trend)
        if not any(x['pattern']=='Breakout & Retest' and x['side']=='SHORT' for x in candidates):continue
        a=atr(h1)
        if a is None:continue
        id_=f'{coin}-{close_ms}'
        if any(e['id']==id_ for e in events):continue
        events.append(dict(id=id_,coin=coin,signal_close_ms=close_ms,signal_utc=utc(close_ms),trend=trend,
                           stop_proxy=latest['h'],atr_at_signal=a,status='AWAIT_ENTRY',hold_bars=0,
                           outcome=None,entry_open_ms=None,entry_proxy=None,target_proxy=None,
                           exit_close_ms=None,exit_proxy=None,gross_r=None,cost_r=None,net_r=None))
    return warnings

def save(state,warnings):
    STATE.write_text(json.dumps(state,indent=2,sort_keys=True)+'\n')
    with EVENTS.open('w',newline='') as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader()
        for e in state['events']:w.writerow({k:e.get(k) for k in FIELDS})
    closed=[e for e in state['events'] if e['status']=='CLOSED']
    report={'version':'2.3.6','frozen_at_utc':utc(state['freeze_ms']),
            'frozen_scanner_sha256':state['scanner_sha256'],'frozen_study_sha256':state['study_sha256'],
            'total_candidates':len(state['events']),'closed':len(closed),
            'mean_net_r':round(sum(e['net_r'] for e in closed)/len(closed),5) if closed else None,
            'sum_net_r':round(sum(e['net_r'] for e in closed),5),
            'outcomes':{x:sum(e['outcome']==x for e in closed) for x in ('TARGET_FIRST','STOP_FIRST','TIME_EXIT')},
            'status_counts':{s:sum(e['status']==s for e in state['events']) for s in sorted(set(e['status'] for e in state['events']))},
            'warnings':warnings,'limitations':['Prospective candle-close observations; next-bar open is a proxy, not a verified fill',
              'Same-bar stop and target conservatively stop first; gaps and execution not modeled',
              'Fees and slippage are assumptions; funding and portfolio risk excluded',
              'Missed signal candles are not retrospectively reconstructed']}
    REPORT.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

def main():
    now_ms=int(time.time()*1000)
    scanner_hash=sha('scanner.py');study_hash=sha(__file__)
    if STATE.exists():
        state=json.loads(STATE.read_text())
        if state['scanner_sha256']!=scanner_hash or state['study_sha256']!=study_hash:
            raise RuntimeError('FROZEN CODE CHANGED. Stop and version a new study, do not overwrite this state.')
    else:
        state=dict(version='2.3.6',freeze_ms=now_ms,scanner_sha256=scanner_hash,
                   study_sha256=study_hash,last_seen={},events=[])
    market={};errors=[]
    for coin in COINS:
        try:market[coin]=(fetch(coin,'1H'),fetch(coin,'4H'))
        except Exception as ex:errors.append(f'{coin}: {ex}')
    if not market:raise RuntimeError('All API fetches failed; state not advanced')
    warnings=process(state,market,now_ms)+errors
    save(state,warnings)
    if errors:raise RuntimeError('Partial fetch failure: '+str(errors))

if __name__=='__main__':main()
