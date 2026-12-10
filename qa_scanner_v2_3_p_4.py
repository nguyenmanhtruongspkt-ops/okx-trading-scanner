"""Read-only historical P.2 ranking replay. Never places orders."""
import csv,json,sys,collections,statistics
from pathlib import Path
from datetime import datetime,timezone
import scanner
from scanner_preview_v2_3_p_1 import evaluate_candidate
from scanner_preview_v2_3_p_2 import rank_candidate
from qa_v2_3_6_3 import fetch
H=3600000; FOUR=4*H
COINS=('BTC','ETH','BNB','SOL','XRP')
FIELDS=['coin','signal_close_utc','pattern','side','trend4','decision','reason','score','entry','stop','target','net_rr_estimate','outcome','net_r_proxy','rank_at_time']

def outcome(c,future):
    entry=c['entry_reference'];stop=c['stop_reference'];target=c['tp_structural_reference'];side=c['side']
    risk=abs(entry-stop)
    if risk<=0:return 'INVALID',None
    cost_r=c.get('cost_r',0)
    for x in future:
        stop_hit=x['l']<=stop if side=='LONG' else x['h']>=stop
        target_hit=x['h']>=target if side=='LONG' else x['l']<=target
        if stop_hit:return 'STOP_FIRST',round(-1-cost_r,6) # conservative if both touched
        if target_hit:return 'TARGET_FIRST',round(abs(target-entry)/risk-cost_r,6)
    last=future[-1]['c'];gross=(last-entry)/risk*(1 if side=='LONG' else -1)
    return 'TIME_EXIT',round(gross-cost_r,6)

def replay():
    data={};errors=[]
    for coin in COINS:
        try:data[coin]=(fetch(coin,'1H',1000),fetch(coin,'4H',400))
        except Exception as e:errors.append(f'{coin}: {type(e).__name__}: {e}')
    events=[];audited=0;context_checks=0
    for coin,(h1,h4) in data.items():
        for i in range(100,len(h1)-6):
            close=h1[i]['ts']+H
            eligible=[x for x in h4 if x['ts']+FOUR<=close]
            if len(eligible)<60:continue
            context_checks+=1
            trend=scanner.trend4(eligible)
            found,*_=scanner.patterns(h1[:i+1],trend)
            for f in found:
                audited+=1
                c=evaluate_candidate(f['side'],h1[i]['c'],h1[:i+1],f['pattern'])
                r=rank_candidate(c,trend,0)
                e=dict.fromkeys(FIELDS,'')
                e.update(coin=coin,signal_close_utc=datetime.fromtimestamp(close/1000,timezone.utc).isoformat(),pattern=f['pattern'],side=f['side'],trend4=trend,decision=r['decision'],reason=r.get('reason',''),score=r['ranking_score_descriptive'],entry=r.get('entry_reference',''),stop=r.get('stop_reference',''),target=r.get('tp_structural_reference',''),net_rr_estimate=r.get('net_rr_estimate',''))
                if r['decision']=='PASS_RESEARCH' and all(k in r for k in ('stop_reference','tp_structural_reference','cost_r')):
                    e['outcome'],e['net_r_proxy']=outcome(r,h1[i+1:i+7])
                events.append(e)
    # rank candidates at the SAME signal close across coins; no future values enter scores
    groups=collections.defaultdict(list)
    for e in events:
        if e['decision']=='PASS_RESEARCH':groups[e['signal_close_utc']].append(e)
    for group in groups.values():
        group.sort(key=lambda e:(-float(e['score']),e['coin'],e['pattern'],e['side']))
        for idx,e in enumerate(group,1):e['rank_at_time']=idx
    Path('qa_scanner_v2_3_p_4_events.csv').write_text('')
    with Path('qa_scanner_v2_3_p_4_events.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader();w.writerows(events)
    passed=[e for e in events if e['decision']=='PASS_RESEARCH' and isinstance(e['net_r_proxy'],float)]
    ranks=collections.defaultdict(list)
    for e in passed:ranks[str(e['rank_at_time'])].append(e['net_r_proxy'])
    summary={k:{'count':len(v),'mean_net_r_proxy':round(statistics.mean(v),4)} for k,v in ranks.items()}
    report={'version':'2.3-P.4','mode':'HISTORICAL_DIAGNOSTIC_NO_ORDERS','generated_utc':datetime.now(timezone.utc).isoformat(),
      'coins_loaded':sorted(data),'errors':errors,'context_windows':context_checks,'pattern_candidates':audited,
      'decision_counts':dict(collections.Counter(e['decision'] for e in events)),
      'pass_with_outcomes':len(passed),'simultaneous_pass_windows':sum(len(v)>1 for v in groups.values()),'rank_outcomes':summary,
      'status':'FAIL' if errors or not data else ('INSUFFICIENT_PASS_EVIDENCE' if not passed else 'DIAGNOSTIC_COMPLETE'),
      'limitations':['Previously inspected historical sample; not independent validation','Six next 1H bars; stop-first if both TP/SL touched; close-based time exit','Reference prices and fee/slippage only; no funding, spread, fills, tick size, liquidation, overlapping positions','A ranking score is not a probability or trading authorization']}
    Path('qa_scanner_v2_3_p_4_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return 1 if errors or not data else 0
if __name__=='__main__':sys.exit(replay())
