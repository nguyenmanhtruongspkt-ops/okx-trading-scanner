"""One-time, idempotent research threshold split. Run in GitHub repository root."""
from pathlib import Path
import re,ast
crypto=Path('scanner_preview_v2_3_p_1.py')
metals=Path('okx_metals_scanner.py')
metals_p1=Path('scanner_preview_metals_p1.py')
if not crypto.is_file() or not metals.is_file():
    raise SystemExit('Missing crypto P.1 or metals scanner in repository root. No files changed.')
original=crypto.read_text()
metals_source=metals.read_text()
pattern=r'(?m)^(MIN_NET_RR\s*=\s*)([0-9]+(?:\.[0-9]+)?)(\s*(?:#.*)?)$'
m=re.search(pattern,original)
if not m:raise SystemExit('Cannot locate MIN_NET_RR assignment. No files changed.')
if float(m.group(2)) not in (1.5,2.0):raise SystemExit('Unexpected existing RR threshold. No files changed.')
# Metals copy is frozen at 2.0 and independent of crypto P.1.
if metals_p1.exists():
    existing=metals_p1.read_text()
    mm=re.search(pattern,existing)
    if not mm or float(mm.group(2))!=2.0:raise SystemExit('Existing metals module conflicts with 2.0. No files changed.')
    metals_text=existing
else:
    metals_text=re.sub(pattern,lambda x:x.group(1)+'2.0'+x.group(3),original,count=1)
crypto_text=re.sub(pattern,lambda x:x.group(1)+'1.5'+x.group(3),original,count=1)
old='from scanner_preview_v2_3_p_1 import evaluate_candidate'
new='from scanner_preview_metals_p1 import evaluate_candidate'
if old in metals_source:
    metals_text_scanner=metals_source.replace(old,new)
elif new in metals_source:
    metals_text_scanner=metals_source
else:raise SystemExit('Unexpected metals import. No files changed.')
for name,text in [('crypto',crypto_text),('metals P1',metals_text),('metals scanner',metals_text_scanner)]:
    ast.parse(text,filename=name)
metals_p1.write_text(metals_text)
crypto.write_text(crypto_text)
metals.write_text(metals_text_scanner)
print('Crypto P.1 MIN_NET_RR = 1.5')
print('Metals independent P.1 MIN_NET_RR = 2.0')
print('Metals scanner now imports scanner_preview_metals_p1')
print('Prospective validation and scanner.py untouched')
