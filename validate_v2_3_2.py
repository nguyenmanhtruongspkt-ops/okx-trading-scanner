"""v2.3.2 conservative event-study correction, NOT live-trading backtest."""
import csv, json, os, time
from datetime import datetime, timezone
from scanner import COINS, fetch, patterns, trend4

HORIZON = 6
FEE_PER_SIDE_BPS = float(os.getenv('FEE_PER_SIDE_BPS', '5'))
SLIPPAGE_PER_SIDE_BPS = float(os.getenv('SLIPPAGE_PER_SIDE_BPS', '2'))
if not (0 <= FEE_PER_SIDE_BPS <= 100 and 0 <= SLIPPAGE_PER_SIDE_BPS <= 100):
    raise ValueError('Fee/slippage bps must be between 0 and 100')

def trend_asof(h4, close_ms):
    available = [x for x in h4 if x['ts'] + 4 * 3600000 <= close_ms]
    return trend4(available) if len(available) >= 60 else None

def simulate(h1, i, candidate):
    bar = h1[i]
    side = candidate['side']
    entry = bar['c']
    stop = bar['l'] if side == 'LONG' else bar['h']
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    target = entry + 2*risk if side == 'LONG' else entry - 2*risk
    if target <= 0:
        return None
    sign = 1 if side == 'LONG' else -1
    mfe = 0.0
    mae = 0.0
    exit_idx = None
    exit_price = None
    outcome = None
    for j in range(i+1, min(i+HORIZON+1, len(h1))):
        future = h1[j]
        # Price excursions are clipped at the assumed exit and never include later bars.
        stop_hit = future['l'] <= stop if sign == 1 else future['h'] >= stop
        target_hit = future['h'] >= target if sign == 1 else future['l'] <= target
        if stop_hit:
            outcome, exit_price = 'STOP_FIRST', stop
        elif target_hit:
            outcome, exit_price = 'TARGET_FIRST', target
        else:
            outcome = 'OPEN'
        if outcome == 'STOP_FIRST':
            best = min(future['h'], target) if sign == 1 else max(future['l'], target)
            worst = stop
        elif outcome == 'TARGET_FIRST':
            best = target
            worst = max(future['l'], stop) if sign == 1 else min(future['h'], stop)
        else:
            best = future['h'] if sign == 1 else future['l']
            worst = future['l'] if sign == 1 else future['h']
        mfe = max(mfe, sign*(best-entry)/risk)
        mae = min(mae, sign*(worst-entry)/risk)
        exit_idx = j
        if outcome != 'OPEN':
            break
    if exit_idx is None:
        return None
    if outcome == 'OPEN':
        outcome = 'TIME_EXIT'
        exit_price = h1[exit_idx]['c']
    gross_r = sign*(exit_price-entry)/risk
    # Cost model: fixed bps on entry and exit notional, normalized by stop distance.
    cost_quote = (FEE_PER_SIDE_BPS + SLIPPAGE_PER_SIDE_BPS) / 10000 * (entry + exit_price)
    net_r = gross_r - cost_quote / risk
    return dict(signal_utc=datetime.fromtimestamp((bar['ts']+3600000)/1000,timezone.utc).isoformat(),
                pattern=candidate['pattern'],side=side,trend_at_signal=candidate['trend'],
                entry_proxy=entry,stop_proxy=stop,target_proxy=target,
                exit_proxy=exit_price,outcome=outcome,holding_bars=exit_idx-i,
                gross_r=round(gross_r,4),cost_r=round(cost_quote/risk,4),net_r=round(net_r,4),
                mfe_r=round(mfe,4),mae_r=round(mae,4),exit_index=exit_idx)

def study(h1,h4,coin):
    trades=[]
    i=25
    while i < len(h1)-HORIZON:
        trend=trend_asof(h4,h1[i]['ts']+3600000)
        if trend is None:
            i+=1
            continue
        candidates,_,_,_,_=patterns(h1[:i+1],trend)
        # Deterministic choice: one candidate per bar; no overlapping positions per coin.
        candidates.sort(key=lambda x:(-x['score'],x['pattern'],x['side']))
        chosen=None
        for c in candidates:
            chosen=simulate(h1,i,dict(c,trend=trend))
            if chosen:break
        if chosen:
            chosen['coin']=coin
            trades.append(chosen)
            i=chosen['exit_index']+1
        else:
            i+=1
    return trades

def main():
    trades=[];errors=[];coverage={}
    for coin in COINS:
        try:
            h1=fetch(coin,'1H');h4=fetch(coin,'4H')
            subset=study(h1,h4,coin)
            trades.extend(subset)
            coverage[coin]=dict(h1=len(h1),h4=len(h4),nonoverlap_events=len(subset))
        except Exception as e:
            errors.append(f'{coin}: {e}')
        time.sleep(.3)
    cols=['coin','signal_utc','pattern','side','trend_at_signal','entry_proxy','stop_proxy','target_proxy','exit_proxy',
          'outcome','holding_bars','gross_r','cost_r','net_r','mfe_r','mae_r']
    with open('validation_events_v2_3_2.csv','w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=cols)
        writer.writeheader()
        for t in trades:writer.writerow({k:t[k] for k in cols})
    summary={}
    for t in trades:
        s=summary.setdefault(t['coin'],dict(events=0,target_first=0,stop_first=0,time_exit=0,net_r_sum=0.0))
        s['events']+=1
        s['target_first']+=t['outcome']=='TARGET_FIRST'
        s['stop_first']+=t['outcome']=='STOP_FIRST'
        s['time_exit']+=t['outcome']=='TIME_EXIT'
        s['net_r_sum']+=t['net_r']
    for s in summary.values():s['net_r_sum']=round(s['net_r_sum'],4)
    report=dict(version='2.3.2',generated_utc=datetime.now(timezone.utc).isoformat(),coverage=coverage,
                total_events=len(trades),summary=summary,errors=errors,
                assumptions=dict(horizon_1h_bars=HORIZON,fee_per_side_bps=FEE_PER_SIDE_BPS,
                                 slippage_per_side_bps=SLIPPAGE_PER_SIDE_BPS,stop_first_if_both_touched=True,
                                 entry='signal close proxy',stop='signal candle extreme proxy',
                                 unresolved='time exit at final candle close'),
                limitations=['Research proxy, not executable backtest; no actual fills, funding or liquidation model',
                             'MFE/MAE bounded by first exit bar; intrabar path unknown',
                             'Fixed bps costs are assumptions, not verified OKX account fees',
                             'Only up to 100 candles per timeframe; insufficient statistical sample',
                             'No cross-coin portfolio overlap prevention, only per-coin',
                             'No walk-forward split, 15M confirmation, or historical pagination'])
    with open('validation_report_v2_3_2.json','w',encoding='utf-8') as f:json.dump(report,f,indent=2,ensure_ascii=False)
    print('v2.3.2 corrected study:',len(trades),'non-overlapping events',summary,'errors',errors)
    if not coverage:raise RuntimeError('No valid data')
if __name__=='__main__':main()
