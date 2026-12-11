"""Research-only US equity extension of P.2. No orders; no Telegram by default."""
import json, time, traceback
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TICKERS = ('NVDA', 'INTC', 'GOOGL', 'TSLA')
NY = ZoneInfo('America/New_York')


def fetch_stock(ticker):
    import yfinance as yf
    df = yf.Ticker(ticker).history(period='180d', interval='1h', auto_adjust=True, prepost=False)
    if df.empty:
        raise ValueError('No hourly data')
    rows=[]
    for dt, x in df.iterrows():
        local=dt.to_pydatetime().astimezone(NY)
        # Use regular-session bars only; exclude the potentially incomplete latest bar later.
        if local.weekday() >= 5 or not (9 <= local.hour <= 15):
            continue
        vals=[float(x[k]) for k in ('Open','High','Low','Close')]
        if min(vals)<=0 or not (vals[1]>=max(vals[0],vals[3]) and vals[2]<=min(vals[0],vals[3])):
            continue
        rows.append(dict(ts=int(dt.timestamp()*1000),o=vals[0],h=vals[1],l=vals[2],c=vals[3],session=local.date().isoformat(),volume=float(x['Volume'])))
    rows.sort(key=lambda x:x['ts'])
    # Yahoo's last bar can be live. Conservative: omit current NY session entirely.
    today=datetime.now(NY).date().isoformat()
    rows=[r for r in rows if r['session']<today]
    if len(rows)<100: raise ValueError(f'Insufficient closed regular-session bars: {len(rows)}')
    return rows


def synthetic_four_hour(rows):
    """Nonstandard 4H context: 4 consecutive regular-session hourly bars, no overnight merge."""
    from itertools import groupby
    out=[]
    for _, group in groupby(rows, key=lambda x:x['session']):
        day=list(group)
        for i in range(0,len(day)-3,4):
            block=day[i:i+4]
            out.append(dict(ts=block[0]['ts'],o=block[0]['o'],h=max(x['h'] for x in block),l=min(x['l'] for x in block),c=block[-1]['c'],volume=sum(x['volume'] for x in block)))
    return out


def run():
    from scanner import trend4, patterns
    from scanner_preview_v2_3_p_1 import evaluate_candidate
    from scanner_preview_v2_3_p_2 import rank_candidate
    report=dict(version='US-STOCK-P2-RESEARCH',generated_utc=datetime.now(timezone.utc).isoformat(),
                tickers=list(TICKERS),mode='RESEARCH_ONLY_NO_ORDERS',market='US_REGULAR_SESSION',rows=[],errors=[],
                caveats=['Nonstandard synthetic 4H bars: four hourly regular-session bars, excluding partial groups',
                         'Uses original crypto P.1 fees/slippage and ATR thresholds ONLY as provisional research assumptions',
                         'Pattern and ranking rules have NOT passed stock-specific validation',
                         'Auto-adjusted Yahoo Finance hourly data; not executable quotes or guaranteed complete history',
                         'Latest NY trading session intentionally excluded to avoid incomplete bars',
                         'No pre/post market, spread, gaps, borrow availability, earnings or real fills modeled'])
    for ticker in TICKERS:
        try:
            h1=fetch_stock(ticker)
            h4=synthetic_four_hour(h1)
            if len(h4)<60: raise ValueError(f'Insufficient synthetic 4H bars: {len(h4)}')
            trend=trend4(h4)
            found,*_=patterns([{k:v for k,v in r.items() if k!='session'} for r in h1],trend)
            cs=[rank_candidate(evaluate_candidate(c['side'],h1[-1]['c'],h1,c['pattern']),trend,0) for c in found]
            cs.sort(key=lambda x:(x['decision']!='PASS_RESEARCH',-(x['ranking_score_descriptive'] or 0)))
            status='WAIT' if not cs else ('PASS_RESEARCH' if any(c['decision']=='PASS_RESEARCH' for c in cs) else 'REJECT_STRUCTURAL')
            report['rows'].append(dict(ticker=ticker,status=status,trend4_synthetic=trend,
                 last_bar_open_utc=datetime.fromtimestamp(h1[-1]['ts']/1000,timezone.utc).isoformat(),
                 last_close=h1[-1]['c'],hourly_bars=len(h1),synthetic_4h_bars=len(h4),candidates=cs))
        except Exception as exc:
            report['errors'].append(dict(ticker=ticker,error=f'{type(exc).__name__}: {exc}'))
    Path('stock_scanner_p2_report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'rows':[{k:v for k,v in r.items() if k!='candidates'} for r in report['rows']], 'errors':report['errors']},indent=2))
    if report['errors'] or len(report['rows'])!=len(TICKERS):
        raise RuntimeError('Stock scanner incomplete; inspect artifact')

if __name__=='__main__':run()
