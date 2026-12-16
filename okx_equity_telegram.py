"""Read-only Telegram summary for OKX equity perpetual research report."""
import json,os,sys,urllib.parse,urllib.request
from datetime import datetime,timezone
from pathlib import Path
REPORT=Path('okx_equity_perps_report.json')

def build(report,now=None):
    now=now or datetime.now(timezone.utc)
    lines=['OKX Equity Perps v1.1 | '+now.strftime('%Y-%m-%d %H:%M UTC'),
           'RESEARCH ONLY | NO ORDERS | TSM / ASML / NVDA']
    for r in report.get('rows',[]):
        sym=r.get('requested','?').split('-')[0]
        ts=r.get('last_1h_open_ms')
        age=(now.timestamp()*1000-(ts+3600000))/60000 if isinstance(ts,(int,float)) else None
        stale=age is not None and (age<0 or age>90)
        status='STALE_DATA' if stale else r.get('status','UNKNOWN')
        age_text=f'{age:.0f}m' if age is not None else 'N/A'
        lines.append(f"{sym}: {status} | 4H {r.get('trend4','?')} | close {r.get('last_close','N/A')} | age {age_text}")
        if status in ('UNAVAILABLE','NOT_LIVE','DATA_ERROR'):
            lines.append('  '+str(r.get('reason','Contract/data unavailable'))[:120]);continue
        if stale:
            lines.append('  Data stale; no current signal assessment');continue
        cs=r.get('candidates',[])
        if not cs:lines.append('  No current setup')
        for c in cs[:2]:
            lines.append(f"  {c.get('pattern','?')} {c.get('side','?')} | {c.get('decision','REVIEW_ONLY')} | {c.get('reason','?')}")
            def fmt(k):
                x=c.get(k)
                return f'{x:g}' if isinstance(x,(float,int)) else 'N/A'
            lines.append('  Entry '+fmt('entry_reference')+' | SL '+fmt('stop_reference')+' | TP '+fmt('tp_structural_reference')+' | Net RR '+fmt('net_rr_estimate'))
            if c.get('decision')=='PASS_RESEARCH':lines.append('  STRUCTURAL PASS ONLY; NOT execution-approved.')
    if report.get('errors'):lines.append('Data errors: '+str(len(report['errors'])))
    lines.append('Not trade advice. Verify fees, funding, integer lots, margin, underlying hours and fills.')
    return '\n'.join(lines)[:3900]

def send(text):
    token=os.environ.get('TELEGRAM_BOT_TOKEN');chat=os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:raise RuntimeError('Missing Telegram GitHub Secrets')
    data=urllib.parse.urlencode({'chat_id':chat,'text':text}).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=data)
    with urllib.request.urlopen(req,timeout=25) as response:reply=json.load(response)
    if not reply.get('ok'):raise RuntimeError('Telegram send failed')

if __name__=='__main__':
    report=json.loads(REPORT.read_text())
    if report.get('mode')!='RESEARCH_ONLY_NO_ORDERS':raise RuntimeError('Research-only guard failed')
    message=build(report);print(message)
    if '--dry-run' not in sys.argv:send(message)
