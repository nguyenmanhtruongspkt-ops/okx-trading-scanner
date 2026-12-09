"""OKX Price Action Scanner v2.1: educational watchlist, no order placement."""
import json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone

COINS = ('BTC', 'ETH', 'BNB', 'SOL', 'XRP')
BASE = 'https://www.okx.com/api/v5/market/candles'

def fetch(coin, bar):
    query = urllib.parse.urlencode({'instId': f'{coin}-USDT-SWAP', 'bar': bar, 'limit': 100})
    req = urllib.request.Request(BASE + '?' + query, headers={'User-Agent': 'OKX-PA-Scanner/2.1'})
    with urllib.request.urlopen(req, timeout=25) as response:
        body = json.load(response)
    if body.get('code') != '0':
        raise ValueError('OKX error: ' + str(body.get('msg')))
    rows = []
    for r in body.get('data', []):
        if len(r) < 9 or r[8] != '1':
            continue
        rows.append({'ts': int(r[0]), 'o': float(r[1]), 'h': float(r[2]),
                     'l': float(r[3]), 'c': float(r[4]), 'quote_volume': float(r[7])})
    rows.sort(key=lambda x: x['ts'])
    if len(rows) < 60 or any(x['l'] <= 0 or x['h'] < x['l'] for x in rows):
        raise ValueError('Insufficient or invalid completed candles')
    return rows

def swings(rows, width=2):
    highs, lows = [], []
    for i in range(width, len(rows)-width):
        segment = rows[i-width:i+width+1]
        if rows[i]['h'] == max(x['h'] for x in segment) and sum(x['h']==rows[i]['h'] for x in segment)==1:
            highs.append(rows[i]['h'])
        if rows[i]['l'] == min(x['l'] for x in segment) and sum(x['l']==rows[i]['l'] for x in segment)==1:
            lows.append(rows[i]['l'])
    return highs, lows

def trend4(rows):
    hi, lo = swings(rows[-65:])
    if len(hi) < 2 or len(lo) < 2:
        return 'MIXED', 'Not enough confirmed swing pivots'
    if hi[-1] > hi[-2] and lo[-1] > lo[-2]:
        return 'UP', 'Higher swing high and higher swing low'
    if hi[-1] < hi[-2] and lo[-1] < lo[-2]:
        return 'DOWN', 'Lower swing high and lower swing low'
    return 'MIXED', 'Conflicting swing highs and lows'

def evaluate(coin):
    h1, h4 = fetch(coin, '1H'), fetch(coin, '4H')
    t, why = trend4(h4)
    latest = h1[-1]
    prior = h1[-21:-1]
    resistance = max(x['h'] for x in prior)
    support = min(x['l'] for x in prior)
    span = latest['h'] - latest['l']
    avg_span = sum(x['h']-x['l'] for x in h1[-21:-1]) / 20
    avg_volume = sum(x['quote_volume'] for x in h1[-21:-1]) / 20
    vol_ratio = latest['quote_volume'] / avg_volume if avg_volume else 0
    # Confirmation based on a completed 1H candle, with a simple volume and range gate.
    bullish = latest['c'] > resistance and latest['c'] > latest['o'] and t == 'UP'
    bearish = latest['c'] < support and latest['c'] < latest['o'] and t == 'DOWN'
    strong = span >= 0.8 * avg_span and vol_ratio >= 1.1
    near = 0.35 * avg_span
    if bullish or bearish:
        direction = 'LONG' if bullish else 'SHORT'
        status = 'WATCH RETEST' if strong else 'WATCH WEAK BREAK'
        score = 60 + (15 if strong else 0) + (10 if vol_ratio >= 1.5 else 0)
        explanation = '1H closed beyond previous 20-bar range; wait for a valid retest and rejection'
    elif t == 'UP' and resistance-latest['c'] <= near and latest['c'] <= resistance:
        direction, status, score = 'LONG', 'WATCH', 40
        explanation = 'Price near 1H resistance, no confirmed breakout'
    elif t == 'DOWN' and latest['c']-support <= near and latest['c'] >= support:
        direction, status, score = 'SHORT', 'WATCH', 40
        explanation = 'Price near 1H support, no confirmed breakdown'
    else:
        direction, status, score = 'NONE', 'WAIT', 0
        explanation = 'No aligned completed-candle breakout or proximity setup'
    return {'coin': coin, 'trend4': t, 'trend_reason': why, 'direction': direction,
            'status': status, 'score': score, 'close': latest['c'],
            'support': support, 'resistance': resistance, 'volume_ratio': round(vol_ratio,2),
            'reason': explanation, 'missing': 'Retest confirmation, invalidation/SL, net R:R, fee/funding check',
            'last_closed_1h_utc': datetime.fromtimestamp(latest['ts']/1000,timezone.utc).isoformat()}

def send_telegram(text):
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('Telegram secrets absent; saved report only')
        return
    url = 'https://api.telegram.org/bot' + token + '/sendMessage'
    req = urllib.request.Request(url, data=urllib.parse.urlencode({'chat_id': chat, 'text': text}).encode())
    with urllib.request.urlopen(req, timeout=25) as response:
        body = json.load(response)
    if not body.get('ok'):
        raise RuntimeError('Telegram API rejected message')

def main():
    result, errors = [], []
    for coin in COINS:
        try:
            result.append(evaluate(coin))
        except Exception as exc:
            errors.append(f'{coin}: {exc}')
        time.sleep(0.3)
    result.sort(key=lambda x: x['score'], reverse=True)
    report = {'version':'2.1','generated_utc':datetime.now(timezone.utc).isoformat(),
              'results':result,'errors':errors,
              'disclaimer':'Watchlist only. Score is heuristic, not probability. No entry or orders.'}
    with open('report.json','w',encoding='utf-8') as f:
        json.dump(report,f,indent=2,ensure_ascii=False)
    lines = ['OKX PA Scanner v2.1 | '+report['generated_utc'][:16]+' UTC',
             'WATCHLIST ONLY - no orders / no entry signals']
    for x in result:
        lines.append(f"{x['coin']}: {x['status']} {x['direction']} | {x['score']}/100 | 4H {x['trend4']} | close {x['close']:g}")
        lines.append(f"  1H S/R {x['support']:g} / {x['resistance']:g} | {x['reason']}")
    if errors:
        lines.append('ERRORS: '+'; '.join(errors))
    lines.append('Retest + SL + net R:R >= 2 + fees/funding required before trade. Scores are not win probabilities.')
    print('\n'.join(lines))
    if not result:
        raise RuntimeError('No valid market data')
    send_telegram('\n'.join(lines))

if __name__ == '__main__':
    main()
