"""Attribution of v2.3.3 research events. Descriptive only, no optimization."""
import csv, json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SOURCE=Path('events_v2_3_3.csv')
if not SOURCE.exists():
    raise FileNotFoundError('events_v2_3_3.csv missing: run v2.3.3 before attribution')
with SOURCE.open(newline='',encoding='utf-8-sig') as f:
    data=list(csv.DictReader(f))
REQUIRED={'coin','signal_utc','split','pattern','side','trend','outcome','net_r','gross_r','cost_r','mfe_r','mae_r','hold_bars'}
if not data or not REQUIRED.issubset(data[0]):
    raise ValueError('Missing or empty v2.3.3 events CSV')
for r in data:
    for field in ('net_r','gross_r','cost_r','mfe_r','mae_r','hold_bars'):
        r[field]=float(r[field])
        if not math.isfinite(r[field]):raise ValueError('Nonfinite value: '+field)
    r['alignment']=('MIXED' if r['trend']=='MIXED' else
                    'ALIGNED' if (r['side']=='LONG' and r['trend']=='UP') or (r['side']=='SHORT' and r['trend']=='DOWN') else 'COUNTER_TREND')
    r['net_positive']=r['net_r']>0

def summarize(items):
    n=len(items)
    if not n:return {'events':0,'avg_net_r':None,'net_r_sum':0,'target_first':0,'stop_first':0,'time_exit':0}
    return {'events':n,'avg_net_r':round(sum(x['net_r'] for x in items)/n,4),
            'net_r_sum':round(sum(x['net_r'] for x in items),4),
            'target_first':sum(x['outcome']=='TARGET_FIRST' for x in items),
            'stop_first':sum(x['outcome']=='STOP_FIRST' for x in items),
            'time_exit':sum(x['outcome']=='TIME_EXIT' for x in items),
            'positive_net_events':sum(x['net_positive'] for x in items),
            'avg_cost_r':round(sum(x['cost_r'] for x in items)/n,4),
            'avg_mfe_r':round(sum(x['mfe_r'] for x in items)/n,4),
            'avg_mae_r':round(sum(x['mae_r'] for x in items)/n,4)}

dimensions=[('split',),('coin','split'),('pattern','split'),('side','split'),
            ('alignment','split'),('pattern','alignment','split'),('coin','pattern','split'),
            ('coin','side','split')]
rows=[]
for dims in dimensions:
    groups=defaultdict(list)
    for r in data:groups[tuple(r[k] for k in dims)].append(r)
    for key,items in sorted(groups.items()):
        summary=summarize(items)
        rows.append(dict(group_by=' + '.join(dims),group=' | '.join(key),**summary))

# Explicit diagnostics, not causal claims or parameter recommendations.
holdout=[r for r in data if r['split']=='HOLDOUT_30']
development=[r for r in data if r['split']=='DEVELOPMENT_70']
by_pattern={p:{s:summarize([r for r in data if r['pattern']==p and r['split']==s])
               for s in ('DEVELOPMENT_70','HOLDOUT_30')}
            for p in sorted({r['pattern'] for r in data})}
flags=[]
for p,part in by_pattern.items():
    dev,ho=part['DEVELOPMENT_70'],part['HOLDOUT_30']
    if ho['events']<20:
        flags.append(f'{p}: only {ho["events"]} holdout events; low sample')
    if dev['events'] and ho['events'] and dev['avg_net_r']>0 and ho['avg_net_r']<=0:
        flags.append(f'{p}: positive development average but nonpositive holdout average')
    if ho['events'] and ho['avg_net_r']<0:
        flags.append(f'{p}: negative holdout average; not validated')

report={'version':'2.3.4','generated_utc':datetime.now(timezone.utc).isoformat(),
        'source':'events_v2_3_3.csv','overall':summarize(data),
        'development':summarize(development),'holdout':summarize(holdout),
        'by_pattern':by_pattern,'diagnostic_flags':flags,
        'method':'Descriptive stratification; no model fitting, optimization, significance testing or causal inference.',
        'cautions':['Groups overlap across dimensions; never add their counts.',
                    'No causal proof that trend alignment, pattern or costs caused losses.',
                    'No intrabar path, real fills, funding or liquidation.',
                    'Holdout is already inspected: do not tune on it and still call it untouched.',
                    'If a new rule is selected, freeze it and validate on later unseen data.']}
Path('attribution_report_v2_3_4.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
fields=['group_by','group','events','avg_net_r','net_r_sum','target_first','stop_first','time_exit','positive_net_events','avg_cost_r','avg_mfe_r','avg_mae_r']
with open('attribution_groups_v2_3_4.csv','w',newline='',encoding='utf-8') as f:
    writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
print('Attribution v2.3.4:',len(data),'events')
print('Development:',report['development'])
print('Holdout:',report['holdout'])
print('Flags:',*flags,sep='\n- ')
