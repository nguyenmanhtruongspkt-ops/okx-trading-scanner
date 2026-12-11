"""Research-only Telegram digest for OKX metals. No trade execution."""
import json,os,sys,urllib.parse,urllib.request,datetime,pathlib
REPORT=pathlib.Path('okx_metals_report.json')

def build_message(report, now=None):
    now=now or datetime.datetime.now(datetime.timezone.utc)
    lines=['OKX Metals Scanner v1.1 | '+now.strftime('%Y-%m-%d %H:%M UTC'),
           'RESEARCH WATCHLIST ONLY | NO ORDERS',
           'XAU / XAG perpetual | 1H setup, 4H trend']
    for r in report.get('rows',[]):
        symbol=r.get('instId','?').split('-')[0]
        ts=r.get('last_closed_1h_open_ms')
        age=(now.timestamp()*1000-(ts+3600000))/60000 if isinstance(ts,(int,float)) else float('inf')
        stale=age<0 or age>90
        status='STALE_DATA' if stale else r.get('status','UNKNOWN')
        lines.append(f"{symbol}: {status} | 4H {r.get('trend4','?')} | Last close {r.get('last_close','?')} | age {age:.0f}m")
        if stale:
            lines.append('  Data stale: do not interpret candidates as current signals.')
            continue
        candidates=r.get('candidates',[])
        if not candidates:lines.append('  No current setup')
        for c in candidates[:3]:
            decision=c.get('decision','REVIEW_ONLY')
            lines.append(f"  {c.get('pattern','?')} {c.get('side','?')} | {decision} | {c.get('reason','?')}")
            def fmt(k):
                v=c.get(k)
                return f'{v:g}' if isinstance(v,(int,float)) else 'N/A'
            lines.append('  Entry '+fmt('entry_reference')+' | SL '+fmt('stop_reference')+' | TP '+fmt('tp_structural_reference')+' | Net RR '+fmt('net_rr_estimate'))
            if decision=='PASS_RESEARCH':lines.append('  STRUCTURAL PASS ONLY: not execution-approved; costs/contract sizing/funding unverified.')
    for e in report.get('errors',[]):lines.append('ERROR: '+str(e.get('instId','?'))+' '+str(e.get('error','?'))[:180])
    lines.append('No trade approval. Verify fees, funding, integer contracts, margin and live market price.')
    return '\n'.join(lines)[:3900]

def send(text):
    token=os.getenv('TELEGRAM_BOT_TOKEN');chat=os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:raise RuntimeError('Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID GitHub secrets')
    body=urllib.parse.urlencode({'chat_id':chat,'text':text,'disable_web_page_preview':'true'}).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=body)
    with urllib.request.urlopen(req,timeout=25) as response:reply=json.load(response)
    if not reply.get('ok'):raise RuntimeError('Telegram rejected message')
    return 'SENT'

if __name__=='__main__':
    data=json.loads(REPORT.read_text())
    if data.get('mode')!='RESEARCH_ONLY_NO_ORDERS':raise RuntimeError('Research-only guard failed')
    msg=build_message(data)
    print(msg)
    if '--dry-run' in sys.argv:print('DRY_RUN_NO_SEND')
    else:print(send(msg))
