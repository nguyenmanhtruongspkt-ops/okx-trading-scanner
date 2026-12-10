"""v2.3-P.2 opportunity ranking; no orders, no mutation of frozen scanner."""
import json,os,time,urllib.parse,urllib.request
from pathlib import Path
from datetime import datetime,timezone
from scanner import COINS,fetch,trend4,patterns
from scanner_preview_v2_3_p_1 import evaluate_candidate

MAX_AGE_MIN=90
# These are descriptive priorities, not win probabilities or statistically calibrated scores.
PATTERN_CAUTION={'Trend Pullback':'HISTORICAL_WEAK','False Breakout':'HISTORICAL_WEAK',
                 'Range Reversal':'HISTORICAL_UNSTABLE','Breakout & Retest':'HISTORICAL_MIXED'}

def rank_candidate(candidate,trend,age):
    side=candidate['side'];aligned=(trend=='UP' and side=='LONG') or (trend=='DOWN' and side=='SHORT')
    status=candidate['status'];reason=candidate.get('reason','')
    if status=='STRUCTURAL_PASS_RESEARCH':
        decision='PASS_RESEARCH'
    elif reason in ('STOP_TOO_NARROW','COST_TOO_HIGH','STRUCTURAL_NET_RR_BELOW_2','NO_STRUCTURAL_STOP_OR_TARGET','NO_CONFIRMED_SWING'):
        decision='REJECT_STRUCTURAL'
    else:decision='WATCH_REVIEW'
    if age<0 or age>MAX_AGE_MIN:decision='REJECT_STALE'
    # Rank ONLY structural-pass candidates. A high score never overrides rejection.
    score=None
    if decision=='PASS_RESEARCH':
        rr=min(max(candidate.get('net_rr_estimate',0),0),4)
        cost=max(candidate.get('cost_r',1),0)
        score=round(40+min(rr,4)*8+(10 if aligned else 0)+(5 if trend=='MIXED' else 0)+max(0,10-20*cost),2)
    return {**candidate,'decision':decision,'ranking_score_descriptive':score,
            'trend_alignment':'ALIGNED' if aligned else ('MIXED' if trend=='MIXED' else 'COUNTER_TREND'),
            'pattern_evidence_caution':PATTERN_CAUTION.get(candidate['pattern'],'UNVALIDATED'),
            'score_warning':'Not probability, expected return or trade approval'}

def evaluate(coin,now):
    h1=fetch(coin,'1H');h4=fetch(coin,'4H')
    last=h1[-1];close_ms=last['ts']+3600000;age=(now-close_ms)/60000
    if age<0 or age>MAX_AGE_MIN:return {'coin':coin,'status':'REJECT_STALE','age_min':round(age,1),'candidates':[]}
    eligible=[x for x in h4 if x['ts']+14400000<=close_ms]
    if len(eligible)<60:return {'coin':coin,'status':'REJECT_INSUFFICIENT_4H','candidates':[]}
    trend=trend4(eligible);found,*_=patterns(h1,trend)
    candidates=[rank_candidate(evaluate_candidate(c['side'],last['c'],h1,c['pattern']),trend,age) for c in found]
    candidates.sort(key=lambda x:(x['decision']!='PASS_RESEARCH',-(x['ranking_score_descriptive'] or 0),x['pattern'],x['side']))
    status='WAIT' if not candidates else ('PASS_RESEARCH' if any(x['decision']=='PASS_RESEARCH' for x in candidates) else 'REJECT_STRUCTURAL')
    return {'coin':coin,'status':status,'trend4':trend,'age_min':round(age,1),
            'signal_close_utc':datetime.fromtimestamp(close_ms/1000,timezone.utc).isoformat(),
            'candidates':candidates}

def telegram(text):
    token=os.getenv('TELEGRAM_BOT_TOKEN');chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:return 'SKIPPED_NO_SECRETS'
    data=urllib.parse.urlencode({'chat_id':chat,'text':text}).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=data)
    with urllib.request.urlopen(req,timeout=20) as r:reply=json.load(r)
    if not reply.get('ok'):raise RuntimeError('Telegram rejected message')
    return 'SENT'

def main():
    now=int(time.time()*1000);rows=[];errors=[]
    for coin in COINS:
        try:rows.append(evaluate(coin,now))
        except Exception as ex:errors.append(f'{coin}: {type(ex).__name__}: {ex}')
    rows.sort(key=lambda x:(x['status']!='PASS_RESEARCH',-(max((c['ranking_score_descriptive'] or 0 for c in x.get('candidates',[])),default=0)),x['coin']))
    report={'version':'2.3-P.2','mode':'RESEARCH_ONLY_NO_ORDERS',
            'generated_utc':datetime.now(timezone.utc).isoformat(),'rows':rows,'errors':errors,
            'notes':['Scores are descriptive, not probabilities','Rejected setups are never promoted by ranking',
                     'Historical pattern cautions are qualitative, not calibrated reliability estimates',
                     'No live fills, funding, spread, OKX contract sizing, liquidation or portfolio overlap check']}
    Path('scanner_preview_v2_3_p_2_report.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['OKX v2.3-P.2 | RESEARCH RANKING | NO ORDERS']
    for r in rows:
        lines.append(f"{r['coin']} {r['status']} | 4H {r.get('trend4','?')}")
        for c in r.get('candidates',[])[:2]:
            line=f"  {c['pattern']} {c['side']} | {c['decision']} | {c.get('reason','')} | {c['trend_alignment']}"
            if c['ranking_score_descriptive'] is not None:line+=f" | descriptive score {c['ranking_score_descriptive']:.1f} | net RR {c['net_rr_estimate']:.2f}"
            lines.append(line)
    lines.append('Scores are NOT win probabilities. No trade signals; fee/slip assumed; funding/fills unverified.')
    message='\n'.join(lines);print(message)
    if os.getenv('SEND_RESEARCH_TELEGRAM','false').lower()=='true':print('Telegram:',telegram(message))
    if errors or not rows:raise RuntimeError('Incomplete market data; inspect report')
if __name__=='__main__':main()
