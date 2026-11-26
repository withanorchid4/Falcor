"""Summarize raw GPU timestamps and byte-level equivalence; no outlier deletion."""
import json,statistics,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'build/falcor-traversal/ablation-native-1127'
names={-1:'official',0:'A',1:'B',2:'C',3:'D-invalid',4:'E'}
def summary(a):
 a=sorted(a)
 def q(p):
  x=(len(a)-1)*p;i=int(x);return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(x-i)
 return {'n':len(a),'mean':statistics.mean(a),'median':statistics.median(a),'std':statistics.stdev(a),'p05':q(.05),'p95':q(.95)}
combined={k:[] for k in names};runs={};diffs={}
for r in (3,4,5):
 p=OUT/f'run-{r}';d=json.loads((p/'results.json').read_text());run={}
 for k,n in names.items():
  a=[s['stats']['traceMs'] for s in d['samples'] if s['variant']==k];combined[k]+=a;run[n]=summary(a)
 runs[str(r)]={'timings':run,'validation':d['validation']}
 a=list(struct.iter_unpack('4f',(p/'A.bin').read_bytes()));b=list(struct.iter_unpack('4f',(p/'D.bin').read_bytes()))
 x=[(u,v) for u,v in zip(a,b) if u!=v]
 diffs[str(r)]={'differentPixels':len(x),'hitMismatch':sum(u[2]!=v[2] for u,v in x),'iterMismatch':sum(u[1]!=v[1] for u,v in x),'maxAbsT':max((abs(u[0]-v[0]) for u,v in x),default=0)}
res={'runs':runs,'combined':{names[k]:summary(a) for k,a in combined.items()},'Ddifferences':diffs}
(OUT/'summary.json').write_text(json.dumps(res,indent=2));print(json.dumps(res,indent=2))
