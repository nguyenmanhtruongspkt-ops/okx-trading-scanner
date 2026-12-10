"""P.7 candle-level audit, read-only. Requires existing frozen scanner/P.1/P.2/QA.3 modules."""
import csv,json,sys,collections,math
from pathlib import Path
from datetime import datetime,timezone
import scanner
from scanner_preview_v2_3_p_1 import evaluate_candidate,atr,MIN_ATR,MAX_COST_R,MIN_NET_RR,FEE_BPS,SLIP_BPS
from scanner_preview_v2_3_p_2 import rank_candidate
from qa_v2_3_6_3 import fetch
H=3600000; FOUR=4*H
COINS=('BTC','ETH','BNB','SOL','XRP')
FIELDS=['coin','signal_close_utc','pattern','side','trend4','entry','stop','target','atr','stop_atr','cost_r','net_rr','decision','first_reason','all_failed_checks','stop_pivot_ts','target_pivot_ts','stop_pivot_confirmed_at_signal','target_pivot_confirmed_at_signal','next_target','data_hash_context']

def pivots(rows):
    hi=[];lo=[]
    # Reproduce P.1's window rows[-70:-1] and unique 5-bar pivot criterion.
    window=rows[-70:-1]
    for j in range(2,len(window)-2):
        c=window[j];neighbors=window[j-2:j+3]
        if c['h']==max(x['h'] for x in neighbors) and sum(x['h']==c['h'] for x in neighbors)==1:
            hi.append((c['h'],c['ts'],window[j+2]['ts']+H))
        if c['l']==min(x['l'] for x in neighbors) and sum(x['l']==c['l'] for x in neighbors)==1:
            lo.append((c['l'],c['ts'],window[j+2]['ts']+H))
    return hi,lo

def main():
    rows=[];errors=[];manifest={}
    for coin in COINS:
        try:
            h1=fetch(coin,'1H',1000);h4=fetch(coin,'4H',400)
            if any(b['ts']-a['ts']!=H for a,b in zip(h1,h1[1:])):raise ValueError('1H gap')
            if any(b['ts']-a['ts']!=FOUR for a,b in zip(h4,h4[1:])):raise ValueError('4H gap')
            manifest[coin]={'h1':len(h1),'h4':len(h4),'first_1h_ts':h1[0]['ts'],'last_1h_ts':h1[-1]['ts']}
            for i in range(100,len(h1)-6):
                prefix=h1[:i+1];close=h1[i]['ts']+H
                eligible=[x for x in h4 if x['ts']+FOUR<=close]
                if len(eligible)<60:continue
                trend=scanner.trend4(eligible);found,*_=scanner.patterns(prefix,trend)
                for candidate in found:
                    side=candidate['side'];pattern=candidate['pattern'];entry=prefix[-1]['c']
                    base=evaluate_candidate(side,entry,prefix,pattern)
                    ranked=rank_candidate(base,trend,0)
                    high,low=pivots(prefix)
                    stops=([x for x in low if x[0]<entry] if side=='LONG' else [x for x in high if x[0]>entry])
                    targets=([x for x in high if x[0]>entry] if side=='LONG' else [x for x in low if x[0]<entry])
                    stop_p=(max(stops,key=lambda x:x[0]) if side=='LONG' else min(stops,key=lambda x:x[0])) if stops else None
                    target_p=(min(targets,key=lambda x:x[0]) if side=='LONG' else max(targets,key=lambda x:x[0])) if targets else None
                    further=sorted([x[0] for x in targets if target_p and (x[0]>target_p[0] if side=='LONG' else x[0]<target_p[0])],reverse=(side=='SHORT'))
                    a=atr(prefix);risk=abs(entry-stop_p[0]) if stop_p else None
                    stop_atr=risk/a if risk is not None and a and a>0 else None
                    # Independent diagnostics; do not modify P.1 first-failure decision.
                    fails=[]
                    if not stop_p or not target_p:fails.append('MISSING_STRUCTURAL_LEVEL')
                    if stop_atr is not None and stop_atr<MIN_ATR:fails.append('STOP_TOO_NARROW')
                    cost_r=base.get('cost_r');rr=base.get('net_rr_estimate')
                    if cost_r is not None and cost_r>MAX_COST_R:fails.append('COST_TOO_HIGH')
                    if rr is not None and rr<MIN_NET_RR:fails.append('NET_RR_BELOW_2')
                    if not fails and ranked['decision']!='PASS_RESEARCH':fails.append('UNRESOLVED_FIRST_FAILURE')
                    rows.append(dict(coin=coin,signal_close_utc=datetime.fromtimestamp(close/1000,timezone.utc).isoformat(),pattern=pattern,side=side,trend4=trend,entry=entry,stop=stop_p[0] if stop_p else '',target=target_p[0] if target_p else '',atr=a,stop_atr=stop_atr,cost_r=cost_r,net_rr=rr,decision=ranked['decision'],first_reason=base.get('reason',''),all_failed_checks=';'.join(fails),stop_pivot_ts=stop_p[1] if stop_p else '',target_pivot_ts=target_p[1] if target_p else '',stop_pivot_confirmed_at_signal=bool(stop_p and stop_p[2]<=close),target_pivot_confirmed_at_signal=bool(target_p and target_p[2]<=close),next_target=further[0] if further else '',data_hash_context=f'{prefix[0]["ts"]}:{prefix[-1]["ts"]}:{eligible[-1]["ts"]}'))
        except Exception as ex:errors.append(f'{coin}: {type(ex).__name__}: {ex}')
    with Path('qa_scanner_v2_3_p_7_events.csv').open('w',newline='') as out:
        w=csv.DictWriter(out,FIELDS);w.writeheader();w.writerows(rows)
    reasons=collections.Counter(r['first_reason'] for r in rows)
    failed=collections.Counter(k for r in rows for k in r['all_failed_checks'].split(';') if k)
    unconfirmed=sum(1 for r in rows if r['stop_pivot_ts'] and r['stop_pivot_confirmed_at_signal'] is False or r['target_pivot_ts'] and r['target_pivot_confirmed_at_signal'] is False)
    report={'version':'2.3-P.7','mode':'CANDLE_LEVEL_RESEARCH_ONLY_NO_ORDERS','generated_utc':datetime.now(timezone.utc).isoformat(),'manifest':manifest,'candidate_count':len(rows),'first_reasons':dict(reasons),'all_diagnostic_failures':dict(failed),'unconfirmed_pivot_candidates':unconfirmed,'errors':errors,'status':'FAIL' if errors or not rows else 'DIAGNOSTIC_COMPLETE','assumptions':{'fee_bps_per_side':FEE_BPS,'slip_bps_per_side':SLIP_BPS,'min_stop_atr':MIN_ATR,'max_cost_r':MAX_COST_R,'min_net_rr':MIN_NET_RR},'limitations':['Uses P.1 heuristic swing selection; pivot timestamps and confirmation are diagnostic, not independent structural truth','Historical data previously inspected; not out-of-sample','Alternative target is descriptive only and never used to promote REJECT','No actual fills, funding, order sizing or liquidation analysis','No change to frozen strategy or prospective state']}
    Path('qa_scanner_v2_3_p_7_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'candidates':len(rows),'errors':errors,'first_reasons':dict(reasons)},indent=2))
    return 1 if errors or not rows else 0
if __name__=='__main__':sys.exit(main())
