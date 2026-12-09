"""v2.3.5 frozen, descriptive hypothesis comparisons on v2.3.3 events.
No strategy optimization, orders, or claims of statistical significance.
"""
import csv, json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SOURCE=Path('events_v2_3_3.csv')
if not SOURCE.exists():raise FileNotFoundError('Missing events_v2_3_3.csv. Run v2.3.3 first.')
with SOURCE.open(newline='',encoding='utf-8-sig') as f:
    events=list(csv.DictReader(f))
required={'coin','split','pattern','side','trend','net_r','gross_r','cost_r','mfe_r','mae_r','outcome'}
if not events or not required.issubset(events[0]):raise ValueError('Invalid v2.3.3 event data')
for e in events:
    for k in ('net_r','gross_r','cost_r','mfe_r','mae_r'):
        e[k]=float(e[k])
        if not math.isfinite(e[k]):raise ValueError('Nonfinite '+k)
    if e['split'] not in ('DEVELOPMENT_70','HOLDOUT_30'):raise ValueError('Unexpected split')
    e['aligned']=e['trend']!='MIXED' and ((e['side']=='LONG' and e['trend']=='UP') or (e['side']=='SHORT' and e['trend']=='DOWN'))

# Explicit hypotheses frozen in code before running; these are retrospective and exploratory.
HYPOTHESES=[
 ('H1','Breakout & Retest versus other patterns',lambda e:e['pattern']=='Breakout & Retest',lambda e:e['pattern']!='Breakout & Retest'),
 ('H2','Trend Pullback versus other patterns',lambda e:e['pattern']=='Trend Pullback',lambda e:e['pattern']!='Trend Pullback'),
 ('H3','False Breakout versus other patterns',lambda e:e['pattern']=='False Breakout',lambda e:e['pattern']!='False Breakout'),
 ('H4','Range Reversal versus other patterns',lambda e:e['pattern']=='Range Reversal',lambda e:e['pattern']!='Range Reversal'),
 ('H5','Trend aligned versus counter-trend (exclude MIXED)',lambda e:e['aligned'],lambda e:e['trend']!='MIXED' and not e['aligned']),
 ('H6','SHORT versus LONG',lambda e:e['side']=='SHORT',lambda e:e['side']=='LONG'),
 ('H7','Breakout & Retest SHORT versus Breakout & Retest LONG',lambda e:e['pattern']=='Breakout & Retest' and e['side']=='SHORT',lambda e:e['pattern']=='Breakout & Retest' and e['side']=='LONG'),
]

def stats(rows):
    n=len(rows)
    if not n:return {'n':0,'mean_net_r':None,'sum_net_r':0,'mean_cost_r':None,'stop_first':0,'target_first':0,'time_exit':0}
    return {'n':n,'mean_net_r':round(sum(e['net_r'] for e in rows)/n,4),
            'sum_net_r':round(sum(e['net_r'] for e in rows),4),
            'mean_cost_r':round(sum(e['cost_r'] for e in rows)/n,4),
            'stop_first':sum(e['outcome']=='STOP_FIRST' for e in rows),
            'target_first':sum(e['outcome']=='TARGET_FIRST' for e in rows),
            'time_exit':sum(e['outcome']=='TIME_EXIT' for e in rows)}

rows=[]
for ident,label,test,control in HYPOTHESES:
    for split in ('DEVELOPMENT_70','HOLDOUT_30'):
        sample=[e for e in events if e['split']==split]
        a=stats([e for e in sample if test(e)])
        b=stats([e for e in sample if control(e)])
        delta=round(a['mean_net_r']-b['mean_net_r'],4) if a['n'] and b['n'] else None
        rows.append(dict(id=ident,hypothesis=label,split=split,group_a=a,group_b=b,
                         difference_mean_net_r=delta,
                         sample_flag='SMALL' if min(a['n'],b['n'])<30 else 'DESCRIPTIVE_ONLY'))

# Additional independent stratification: no simulated strategy selection or changed trades.
by_pattern=[]
for pattern in sorted({e['pattern'] for e in events}):
    for split in ('DEVELOPMENT_70','HOLDOUT_30'):
        for side in ('LONG','SHORT'):
            subset=[e for e in events if e['pattern']==pattern and e['split']==split and e['side']==side]
            by_pattern.append(dict(pattern=pattern,split=split,side=side,**stats(subset)))

report=dict(version='2.3.5',created_utc=datetime.now(timezone.utc).isoformat(),
            source='events_v2_3_3.csv',source_events=len(events),hypotheses=rows,
            stratification=by_pattern,
            status='EXPLORATORY: holdout already inspected in v2.3.3/v2.3.4',
            next_validation='Freeze one proposed rule before collecting genuinely later unseen candles; paper trade only until execution model validated',
            limitations=['Contrasts are observational and not causal effects',
                         'No significance tests; multiple comparisons and small groups can mislead',
                         'Same events are reused in several contrasts, not independent',
                         'Old holdout is contaminated by prior inspection; not a fresh out-of-sample test',
                         'No funding, live fills, intrabar path or portfolio-level execution model'])
Path('hypotheses_report_v2_3_5.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
with open('hypotheses_comparison_v2_3_5.csv','w',newline='',encoding='utf-8') as f:
    cols=['id','hypothesis','split','n_a','mean_a','n_b','mean_b','delta','sample_flag']
    writer=csv.DictWriter(f,fieldnames=cols);writer.writeheader()
    for r in rows:
        writer.writerow(dict(id=r['id'],hypothesis=r['hypothesis'],split=r['split'],n_a=r['group_a']['n'],
                             mean_a=r['group_a']['mean_net_r'],n_b=r['group_b']['n'],mean_b=r['group_b']['mean_net_r'],
                             delta=r['difference_mean_net_r'],sample_flag=r['sample_flag']))
print('v2.3.5:',len(events),'events;',len(rows),'descriptive comparisons')
for r in rows:
    if r['split']=='HOLDOUT_30':print(r['id'],r['hypothesis'],r['group_a']['n'],r['group_b']['n'],r['difference_mean_net_r'])
