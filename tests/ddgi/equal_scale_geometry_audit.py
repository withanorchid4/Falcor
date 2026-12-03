"""CPU audit: common rule distribution at identical visible surface positions.
Request-weighted GPU counters remain separate from this common point set.
"""
from pathlib import Path
import argparse,json,sys,runpy
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args()
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR

def rgb(path):
 with OpenEXR.File(str(path)) as f:
  ch=f.channels();return (ch['RGB'].pixels if 'RGB' in ch else ch['RGBA'].pixels[:,:,:3]).copy()
def one(pattern):
 fs=list(a.directory.glob(pattern));assert len(fs)==1,(pattern,fs);return fs[0]
meta=json.loads((a.directory/'complete.json').read_text(encoding='utf-8'))
first=next(iter(meta['runs'].values()));initial=first['initial'];eye=np.asarray(initial['camera']['position'])
positions=rgb(one('worldcache-accum-16384.Visibility.posW.*.exr'));normal=rgb(one('worldcache-accum-16384.Visibility.normW.*.exr'))
mask=np.linalg.norm(normal,axis=-1)>.5
r=np.linalg.norm(positions[mask].astype(np.float64)-eye,axis=-1)
level=np.floor(np.maximum(0,np.log2(np.maximum(2*r/1.792,1e-30)))).astype(int)
width=.128*2.**level
result={'common_rule':{'minimum_m':.128,'first_radius_m':1.792,'level':'max(0,floor(log2(2r/first)))','distance':'Euclidean'},'point_set':'camera-visible surface positions, identical for all backends; not actual cache resident cells','surface_pixels':int(mask.sum()),'requested_level_histogram':{str(l):int((level==l).sum()) for l in np.unique(level)},'width_quantiles_m':{str(q):float(np.percentile(width,q)) for q in (0,50,90,99,100)},'kajiya_points_beyond_level11':int((level>11).sum())}
(a.directory/'spatial-audit.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
