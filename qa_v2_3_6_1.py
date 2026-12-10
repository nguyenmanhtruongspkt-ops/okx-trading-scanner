"""Isolated QA for frozen prospective_v2_3_6.py; never writes live state."""
import copy,csv,importlib.util,json,sys,tempfile,traceback
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import prospective_v2_3_6 as engine
H=engine.HOUR
START=1800000000000
results=[]
H4=[dict(ts=START+(i-250)*4*H,o=100,h=102,l=98,c=100,volume=100) for i in range(75)]

def check(name,fn):
    try:
        detail=fn();results.append(dict(test=name,status='PASS',detail=str(detail or 'OK')))
    except FileNotFoundError as ex:
        results.append(dict(test=name,status='SKIP',detail=str(ex)))
    except Exception as ex:
        results.append(dict(test=name,status='FAIL',detail=f'{type(ex).__name__}: {ex}'))

def candle(i,o=100,h=101,l=99,c=100):
    return dict(ts=START+i*H,o=o,h=h,l=l,c=c,volume=100)

def case(outcome, both=False):
    rows=[candle(i) for i in range(80)]
    signal=rows[65];signal['h']=103
    if outcome=='TARGET_FIRST':rows[66].update(h=101,l=93)
    elif outcome=='STOP_FIRST':rows[66].update(h=104,l=97)
    elif both:rows[66].update(h=104,l=93)
    e=dict(id='BTC-qa',coin='BTC',signal_close_ms=START+66*H,signal_utc='synthetic',trend='DOWN',stop_proxy=103,atr_at_signal=2,status='AWAIT_ENTRY',hold_bars=0,outcome=None,entry_open_ms=None,entry_proxy=None,target_proxy=None,exit_close_ms=None,exit_proxy=None,gross_r=None,cost_r=None,net_r=None)
    state=dict(freeze_ms=START,last_seen={'BTC':START+79*H},events=[e])
    with patch.object(engine,'patterns',return_value=([],None,None,None,None)):
        engine.process(state,{'BTC':(rows,H4)},START+80*H)
    assert e['status']=='CLOSED',e
    expected='STOP_FIRST' if both else outcome
    assert e['outcome']==expected,(e['outcome'],expected)
    assert e['hold_bars']==(6 if outcome=='TIME_EXIT' else 1),e['hold_bars']
    assert e['net_r']<e['gross_r']
    return f"{e['outcome']}, {e['hold_bars']} bars, net {e['net_r']}R"

check('target-first',lambda:case('TARGET_FIRST'))
check('stop-first',lambda:case('STOP_FIRST'))
check('both-hit-stop-priority',lambda:case('STOP_FIRST',both=True))
check('six-bar-time-exit',lambda:case('TIME_EXIT'))

def filter_case():
    rows=[candle(i) for i in range(80)]
    e=dict(id='x',coin='BTC',signal_close_ms=START+66*H,signal_utc='synthetic',trend='DOWN',stop_proxy=100.01,atr_at_signal=2,status='AWAIT_ENTRY',hold_bars=0,outcome=None)
    st=dict(freeze_ms=START,last_seen={'BTC':START+79*H},events=[e])
    with patch.object(engine,'patterns',return_value=([],None,None,None,None)):
        engine.process(st,{'BTC':(rows,H4)},START+80*H)
    assert e['status']=='FILTERED_AT_ENTRY',e
check('reject-too-tight-stop',filter_case)

def dedup():
    rows=[candle(i) for i in range(80)]
    h4=[dict(candle(i*4),ts=START+(i-250)*4*H) for i in range(75)]
    state=dict(freeze_ms=START+76*H,last_seen={},events=[])
    # Synthetic forced candidate; no market claim.
    with patch.object(engine,'patterns',return_value=([dict(pattern='Breakout & Retest',side='SHORT')],None,None,None,None)),patch.object(engine,'trend4',return_value='DOWN'):
        engine.process(state,{'BTC':(rows,h4)},START+80*H)
        engine.process(state,{'BTC':(rows,h4)},START+80*H)
    assert len(state['events'])==1,state['events']
    assert state['last_seen']['BTC']==START+80*H
    return 'one candidate after duplicate invocation'
check('signal-deduplication',dedup)

def gap():
    rows=[candle(i) for i in range(80) if i!=70]
    st=dict(freeze_ms=START,last_seen={},events=[])
    warnings=engine.process(st,{'BTC':(rows,H4)},START+80*H)
    assert warnings and not st['events']
check('missing-candle-detection',gap)

# Historical file check is descriptive only: NOT replay of the prospective engine.
def historical():
    p=ROOT/'events_v2_3_3.csv'
    if not p.exists():raise FileNotFoundError('SKIP: no historical events CSV available')
    with p.open(newline='') as f:rows=list(csv.DictReader(f))
    chosen=[r for r in rows if r.get('pattern')=='Breakout & Retest' and r.get('side')=='SHORT']
    assert chosen,'Historical H7 events not found'
    return f'{len(chosen)} historical H7 rows checked for schema only (not independent validation)'
check('historical-schema-sanity',historical)

report={'version':'2.3.6-QA.1','mode':'ISOLATED_SYNTHETIC','tests':results,'passed':sum(r['status']=='PASS' for r in results),'failed':sum(r['status']=='FAIL' for r in results),'skipped':sum(r['status']=='SKIP' for r in results),'note':'Synthetic test data; not live trading performance. No live state modified.'}
(ROOT/'qa_report_v2_3_6_1.json').write_text(json.dumps(report,indent=2)+'\n')
with (ROOT/'qa_results_v2_3_6_1.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,['test','status','detail']);w.writeheader();w.writerows(results)
print(json.dumps(report,indent=2))
if report['failed']:sys.exit(1)
