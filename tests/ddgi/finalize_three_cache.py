"""Score both scenes against matching existing PT, then summarize compact metrics."""
from pathlib import Path
import argparse,subprocess,sys,json,hashlib
R=Path(__file__).resolve().parents[2]
P='/onFrameRender/RenderGraphExe::execute()'
def summarize(root):
 result={'gpu':'NVIDIA GeForce RTX 5070','driver':'621.01','resolution':[1920,1080],'new_pt_seconds':0,'scenes':{}}
 for scene in ('sponza','emerald'):
  d=json.loads((root/scene/'scene-metrics.json').read_text());rows={}
  for method,m in d['methods'].items():
   times=d['timing'][method]
   def records(scope,b):return times[scope]['batches'][b]['retained_records_ms']
   import statistics
   # Pair disjoint FG/reconstruct scopes in each frame before median aggregation.
   scopes=[P+'/WorldCache/HalfGather/gpu_time',P+'/Reconstruct/gpu_time']
   combined=[]
   for b in range(3):
    arrays=[records(s,b) for s in scopes]
    if len({len(a) for a in arrays})!=1:raise ValueError('Unpaired FG/reconstruct records')
    combined.append(statistics.median([sum(v) for v in zip(*arrays)]))
   key={'worldcache':'WorldCacheUpdate','sharc':'SHaRCUpdate','kajiya':'KajiyaUpdate'}[method]
   resources=m['run']['final']['cache_resources']
   rows[method]={'mse':m['captures'][str(d['accumulation'])]['mse_linear_hdr'],'hdr_flip':m['captures'][str(d['accumulation'])]['hdr_flip_mean'],'graph_ms':times[P+'/gpu_time']['median_ms'],'update_ms':times[P+'/WorldCache/'+key+'/gpu_time']['median_ms'],'fg_reconstruct_ms':statistics.median(combined),'fg_reconstruct_batch_medians':combined,'resources':resources,'quality_checkpoint_change':m['checkpoint_change']}
  result['scenes'][scene]=rows
 (root/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
 return result
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve()
 for scene in ('sponza','emerald'):
  if scene=='sponza':
   ref=R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures';tag='pt-base-a-65536';normal='mask-base';meta=R/'tests/ddgi/four_gi_reference_sponza.json';extra=[]
  else:
   ref=R/'build/four-gi-scenes-20261202/emerald-reference-r2';tag='reference-final';normal='reference-mask';meta=ref/'complete.json';extra=['--reference-position',str(ref/(normal+'.Visibility.posW.0.exr'))]
  subprocess.run([sys.executable,'-I',str(R/'tests/ddgi/score_three_cache_scenes.py'),str(root/scene),'--reference',str(ref/(tag+'.Accumulate.output.0.exr')),'--reference-normal',str(ref/(normal+'.Visibility.normW.0.exr')),'--reference-meta',str(meta),*extra],check=True,timeout=2400)
 print(json.dumps(summarize(root),indent=2))
if __name__=='__main__':main()
