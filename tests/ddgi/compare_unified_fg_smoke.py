"""Compare fixed-sequence pre/post FG refactor output; no rendering."""
from pathlib import Path
import argparse,json,sys
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR

def read(path):
 with OpenEXR.File(str(path)) as f:
  c=f.channels()
  for name in ('RGBA','RGB'):
   if name in c:return c[name].pixels.copy()
  raise ValueError('RGB(A) required: '+str(path))
def main():
 p=argparse.ArgumentParser();p.add_argument('before',type=Path);p.add_argument('after',type=Path);a=p.parse_args()
 old=json.loads((a.before/'complete.json').read_text(encoding='utf-8'));new=json.loads((a.after/'complete.json').read_text(encoding='utf-8'));assert set(old)==set(new)
 result={}
 for method in old:
  name=method+'.Accumulate.output.0.exr';x=read(a.before/name);y=read(a.after/name)
  assert x.shape==y.shape and np.isfinite(x).all() and np.isfinite(y).all()
  delta=y.astype(np.float64)-x.astype(np.float64)
  result[method]={'bitwiseEqual':x.dtype==y.dtype and x.tobytes()==y.tobytes(),'maxAbsDifference':float(np.max(np.abs(delta))),'rmse':float(np.sqrt(np.mean(delta*delta))),'propertiesEqual':old[method]['properties']==new[method]['properties'],'lightingEqual':old[method]['lighting']==new[method]['lighting']}
 (a.after/'comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
 if not all(r['bitwiseEqual'] and r['propertiesEqual'] and r['lightingEqual'] for r in result.values()):raise SystemExit(1)
if __name__=='__main__':main()
