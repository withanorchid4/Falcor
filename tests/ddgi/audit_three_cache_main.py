"""Verify completed main experiment source, memory and output invariants."""
from pathlib import Path
import argparse,json,hashlib,runpy
R=Path(__file__).resolve().parents[2]
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve();result={}
 validate=runpy.run_path(str(R/'tests/ddgi/test_cache_resource_accounting.py'))['validate_stats']
 for scene in ('sponza','emerald'):
  d=root/scene;meta=json.loads((d/'complete.json').read_text(encoding='utf-8'))
  if meta['stage']!='complete' or set(meta['runs'])!={'worldcache','sharc','kajiya'}:raise ValueError('Incomplete main matrix')
  manifest=json.loads((d/'input-hashes.json').read_text(encoding='utf-8'))
  changes=[x['source'] for x in manifest if hashlib.sha256(Path(x['source']).read_bytes()).hexdigest()!=x['sha256']]
  if changes:raise ValueError('Source drift: '+str(changes))
  for method,run in meta['runs'].items():
   validate(run['final']['cache_resources'])
   if run['quality_end']['cache_resources']!=run['final']['cache_resources']:raise ValueError('Resource inventory changed during timing')
   if run['initial']['camera']!=run['final']['camera'] or run['initial']['lights']!=run['final']['lights']:raise ValueError('Scene state drift')
  result[scene]={'sourceFiles':len(manifest),'sourceUnchanged':True,'resourcesValidated':True,'cameraAndLightsUnchanged':True}
 (root/'integrity.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
