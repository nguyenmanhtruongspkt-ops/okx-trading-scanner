"""OKX PA Scanner v2.2. Research watchlist only; no trading API or orders."""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

COINS = ('BTC', 'ETH', 'BNB', 'SOL', 'XRP')
API = 'https://www.okx.com/api/v5/market/candles'
HOUR_MS = 3_600_000
MAX_SIGNAL_DELAY_MIN = 20


def fetch(coin, bar):
    query = urllib.parse.urlencode({'instId': f'{coin}-USDT-SWAP', 'bar': bar, 'limit': '100'})
    request = urllib.request.Request(API + '?' + query, headers={'User-Agent': 'OKX-PA-Scanner-v2.2'})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.load(response)
    if payload.get('code') != '0':
        raise ValueError('OKX returned: ' + str(payload.get('msg')))
    candles = []
    for row in payload.get('data', []):
        if len(row) < 9 or row[8] != '1':
            continue
        candle = dict(ts=int(row[0]), o=float(row[1]), h=float(row[2]),
                      l=float(row[3]), c=float(row[4]), quote_volume=float(row[7]))
        if not (0 < candle['l'] <= min(candle['o'], candle['c']) <= max(candle['o'], candle['c']) <= candle['h']):
            raise ValueError('Invalid OHLC candle')
        candles.append(candle)
    candles.sort(key=lambda x: x['ts'])
    if len(candles) < 60 or len({x['ts'] for x in candles}) != len(candles):
        raise ValueError('Insufficient or duplicate candles')
    return candles


def pivots(rows, radius=2):
    highs, lows = [], []
    for i in range(radius, len(rows)-radius):
        block = rows[i-radius:i+radius+1]
        if sum(v['h'] == rows[i]['h'] for v in block) == 1 and rows[i]['h'] == max(v['h'] for v in block):
            highs.append((i, rows[i]['h']))
        if sum(v['l'] == rows[i]['l'] for v in block) == 1 and rows[i]['l'] == min(v['l'] for v in block):
            lows.append((i, rows[i]['l']))
    return highs, lows


def structure(rows):
    highs, lows = pivots(rows[-65:])
    if len(highs) < 2 or len(lows) < 2:
        return 'MIXED', 'Not enough confirmed swings'
    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]
    ll = lows[-1][1] < lows[-2][1]
    if hh and hl:
        return 'UP', 'HH + HL'
    if lh and ll:
        return 'DOWN', 'LH + LL'
    return 'MIXED', 'Conflicting swing structure'


def scan_patterns(h1, trend):
    """Heuristic candidates, not validated entries. All use completed candles only."""
    current, prev = h1[-1], h1[-2]
    lookback = h1[-22:-2]
    high = max(c['h'] for c in lookback)
    low = min(c['l'] for c in lookback)
    avg_range = sum(c['h'] - c['l'] for c in lookback) / len(lookback)
    tolerance = max(avg_range * 0.25, current['c'] * 0.001)
    vol_avg = sum(c['quote_volume'] for c in lookback) / len(lookback)
    volume_ratio = current['quote_volume'] / vol_avg if vol_avg > 0 else 0
    candle_range = max(current['h'] - current['l'], 1e-12)
    candidates = []

    def add(name, side, quality, evidence, missing):
        candidates.append(dict(pattern=name, side=side, score=min(85, quality), evidence=evidence, missing=missing))

    # False breakout: wick outside prior range but close back inside, meaningful rejection.
    if current['h'] > high + tolerance * 0.25 and current['c'] < high and (current['h'] - current['c']) / candle_range >= 0.5:
        add('False Breakout', 'SHORT', 55 + (10 if trend == 'DOWN' else 0),
            '1H swept 20-bar high and closed back below', 'Need bearish follow-through and structural stop')
    if current['l'] < low - tolerance * 0.25 and current['c'] > low and (current['c'] - current['l']) / candle_range >= 0.5:
        add('False Breakout', 'LONG', 55 + (10 if trend == 'UP' else 0),
            '1H swept 20-bar low and closed back above', 'Need bullish follow-through and structural stop')

    # Breakout and retest: prior close outside range, latest candle touches broken level and holds.
    older = h1[-23:-3]
    old_high = max(c['h'] for c in older)
    old_low = min(c['l'] for c in older)
    if prev['c'] > old_high and current['l'] <= old_high + tolerance and current['c'] > old_high and current['c'] > current['o']:
        add('Breakout & Retest', 'LONG', 65 + (10 if trend == 'UP' else 0),
            'Previous 1H closed above resistance; latest candle retested and held',
            'Need confirm sustained hold, stop placement and net R:R')
    if prev['c'] < old_low and current['h'] >= old_low - tolerance and current['c'] < old_low and current['c'] < current['o']:
        add('Breakout & Retest', 'SHORT', 65 + (10 if trend == 'DOWN' else 0),
            'Previous 1H closed below support; latest candle retested and rejected',
            'Need confirm sustained rejection, stop placement and net R:R')

    # Trend pullback: prior impulse in 4H direction, latest candle rejects 1H rolling mean zone.
    mean20 = sum(c['c'] for c in h1[-21:-1]) / 20
    if trend == 'UP' and prev['c'] > mean20 and current['l'] <= mean20 + tolerance and current['c'] > mean20 and current['c'] > current['o']:
        add('Trend Pullback', 'LONG', 55 + (10 if volume_ratio >= 1 else 0),
            '4H UP; 1H touched mean-price area and closed bullish above it',
            'Mean is a proxy, not support proof; validate swing support and stop')
    if trend == 'DOWN' and prev['c'] < mean20 and current['h'] >= mean20 - tolerance and current['c'] < mean20 and current['c'] < current['o']:
        add('Trend Pullback', 'SHORT', 55 + (10 if volume_ratio >= 1 else 0),
            '4H DOWN; 1H touched mean-price area and closed bearish below it',
            'Mean is a proxy, not resistance proof; validate swing resistance and stop')

    # Range reversal: range relatively contained, wick rejection near boundary, no clear 4H trend.
    width = high - low
    if trend == 'MIXED' and width > 0 and width <= 7 * avg_range:
        if current['l'] <= low + tolerance and current['c'] > current['o'] and (current['c']-current['l']) / candle_range > 0.65:
            add('Range Reversal', 'LONG', 55, '4H MIXED; bullish rejection near 1H range low',
                'Validate range boundaries, follow-through and stop')
        if current['h'] >= high - tolerance and current['c'] < current['o'] and (current['h']-current['c']) / candle_range > 0.65:
            add('Range Reversal', 'SHORT', 55, '4H MIXED; bearish rejection near 1H range high',
                'Validate range boundaries, follow-through and stop')

    # A separate context score prevents all-zero reports; not a win probability.
    context = (25 if trend != 'MIXED' else 10) + (10 if volume_ratio >= 1 else 0)
    if min(abs(current['c']-high), abs(current['c']-low)) <= avg_range:
        context += 10
    return candidates, min(context, 45), low, high, round(volume_ratio, 2)


def analyze(coin, now_ms):
    h1, h4 = fetch(coin, '1H'), fetch(coin, '4H')
    trend, reason = structure(h4)
    candidates, context, support, resistance, volume_ratio = scan_patterns(h1, trend)
    # Candle timestamp denotes its OPEN; signal age is measured from its CLOSE.
    age_min = (now_ms - (h1[-1]['ts'] + HOUR_MS)) / 60000
    stale = age_min < -2 or age_min > MAX_SIGNAL_DELAY_MIN
    candidates.sort(key=lambda x: x['score'], reverse=True)
    best = candidates[0] if candidates else None
    status = 'STALE / REVIEW ONLY' if stale else ('WATCH' if best else 'WAIT')
    return dict(coin=coin, close=h1[-1]['c'], trend_4h=trend, trend_reason=reason,
                support_1h=support, resistance_1h=resistance, volume_ratio=volume_ratio,
                context_score=context, setup_score=best['score'] if best else 0,
                status=status, top_setup=best, all_candidates=candidates,
                last_closed_1h_utc=datetime.fromtimestamp(h1[-1]['ts']/1000,timezone.utc).isoformat(),
                signal_age_min=round(age_min, 1), stale=stale,
                execution='NOT READY: retest, structural SL, net R:R, funding/fees and live price unverified')


def telegram(message):
    token, chat = os.environ.get('TELEGRAM_BOT_TOKEN'), os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('Missing Telegram secrets; report only')
        return
    endpoint = 'https://api.telegram.org/bot' + token + '/sendMessage'
    request = urllib.request.Request(endpoint, data=urllib.parse.urlencode({'chat_id':chat,'text':message}).encode())
    with urllib.request.urlopen(request, timeout=25) as response:
        reply = json.load(response)
    if not reply.get('ok'):
        raise RuntimeError('Telegram send failed')


def main():
    now = datetime.now(timezone.utc)
    rows, errors = [], []
    for coin in COINS:
        try:
            rows.append(analyze(coin, int(now.timestamp()*1000)))
        except Exception as exc:
            errors.append(f'{coin}: {exc}')
        time.sleep(0.3)
    rows.sort(key=lambda r: (r['setup_score'], r['context_score']), reverse=True)
    report = dict(version='2.2', generated_utc=now.isoformat(), results=rows, errors=errors,
                  disclaimer='Research watchlist only; no orders, entry signals or validated probabilities.')
    with open('report.json', 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    lines = ['OKX PA Scanner v2.2 | ' + now.strftime('%Y-%m-%d %H:%M UTC'),
             'RESEARCH WATCHLIST ONLY - no orders or entry signals']
    for r in rows:
        best = r['top_setup']
        setup = (best['pattern'] + ' ' + best['side']) if best else 'No detected setup'
        lines.append(f"{r['coin']}: {r['status']} | 4H {r['trend_4h']} | Context {r['context_score']}/45 | Setup {r['setup_score']}/85")
        lines.append(f"  {setup} | Close {r['close']:g} | S/R {r['support_1h']:g}/{r['resistance_1h']:g}")
        lines.append(f"  Candle age {r['signal_age_min']:g}m | " + (best['evidence'] if best else 'No candidate matched the 4 pattern rules'))
    if errors:
        lines.append('DATA ERRORS: ' + '; '.join(errors))
    lines.append('Late data = REVIEW ONLY. No entry/SL/TP; validate setup, live price, net R:R >= 2, fees/funding.')
    message = '\n'.join(lines)
    print(message)
    if not rows:
        raise RuntimeError('No valid candles received')
    telegram(message)


if __name__ == '__main__':
    main()
