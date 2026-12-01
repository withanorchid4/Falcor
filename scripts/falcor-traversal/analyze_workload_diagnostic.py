"""Fail-closed offline validation and workload distributions; no performance claims."""
import argparse,json,hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--input',type=Path,default=ROOT/'build/traversal-investigation-1201/01-workload');a=p.parse_args()
native={0:'cascades_considered',1:'top_loop_entries',2:'middle_loop_entries',3:'brick_loop_entries',4:'cascade_root_aabb_tests',5:'stamp_aabb_tests',6:'brick_aabb_tests',7:'valid_brick_candidates',8:'brick_sdf_queries',9:'sdf_samples',11:'iteration_budget_breaks',12:'eighth_nonhit_sample_events',13:'cascade_resume_events',14:'cascade_exit_aabb_tests',20:'hits',21:'misses',23:'inactive_no_primary_triangle'}
snap={1:'top_visits',2:'middle_visits',3:'brick_visits',4:'top_aabb_tests',5:'middle_aabb_tests',6:'brick_aabb_tests',7:'valid_brick_candidates',8:'snap_queries',9:'actual_mask_loads',10:'snap_exit_truncated',11:'near_zero_span_le_1e-6_grid',12:'negative_span',13:'projected_xy_outside',14:'empty_z_range',15:'zero_mask_after_range_clip',16:'snap_hits',17:'nonzero_mask_rejected_depth',20:'hits',21:'misses',22:'budget_exits',23:'inactive_no_primary_triangle'}
def sha(b):return hashlib.sha256(b).hexdigest()
def dist(x):
 u,c=np.unique(x,return_counts=True)
 return {'sum':int(x.sum()),'mean':float(x.mean()),'p50':float(np.quantile(x,.5)),'p95':float(np.quantile(x,.95)),'p99':float(np.quantile(x,.99)),'max':int(x.max()),'nonzeroRays':int(np.count_nonzero(x)),'histogram':{str(int(k)):int(v) for k,v in zip(u,c)}}
def checked(folder,names,size):
 blobs=[(folder/n).read_bytes() for n in names]
 assert all(len(b)==size for b in blobs),'size mismatch '+str(names)
 assert all(b==blobs[0] for b in blobs),'byte mismatch '+str(names)
 return blobs[0]
results=[];failures=[]
for path in sorted(a.input.glob('*/metadata.json')):
 m=json.loads(path.read_text());folder=path.parent
 if not m.get('complete'):
  failures.append({'capture':folder.name,'status':'incomplete','error':m.get('error','process failed before error metadata; inspect process log')});continue
 files=[('',m['resolution'],m['load'],m)]
 files += [(load+'-',cap['resolution'],load,cap) for load,cap in m.get('additionalCaptures',{}).items()]
 for prefix,res,load,cap in files:
  try:
   count=res[0]*res[1];assert count>0
   names=[prefix+'official.bin',prefix+'diagnostic.bin',prefix+'repeat.bin',prefix+'after.bin'] if prefix else ['official.bin','diagnostic.bin','repeat.bin','diagnostic-repeat.bin','official-after.bin']
   reference=checked(folder,names,count*16)
   assert sha(reference)==cap['sha256'],'SHA mismatch'
   assert cap.get('exact',False) if prefix else cap.get('exactDiagnosticOfficial',False),'metadata exact flag false'
   assert cap.get('stableCounters',False),'metadata unstable counters'
   output=np.frombuffer(reference,dtype=np.float32).reshape(-1,4);assert np.all(np.isfinite(output)),'nonfinite output'
   bytes_=checked(folder,[prefix+'workload.u32',prefix+'workload-repeat.u32'],count*24*4)
   raw=np.frombuffer(bytes_,dtype=np.uint32).reshape(-1,24);assert np.all(raw[:,23]<=1),'invalid inactive marker'
   assert np.all((output[:,2]==0)|(output[:,2]==1)),'nonbinary result hit'
   assert np.all(raw[:,20]<=1) and np.all(raw[:,21]<=1),'nonbinary hit/miss slots'
   active=raw[:,23]==0;x=raw[active];assert len(x)>0
   assert np.all(raw[~active,:23]==0) and np.all(output[~active]==0),'inactive output/counters not zero'
   assert not np.any(~active) or load=='diffuse' or load.startswith('diffuse secondary'),'inactive primary pixels'
   assert np.all(x[:,20]+x[:,21]==1),'invalid hit/miss counters'
   assert np.array_equal(x[:,20],output[active,2].astype(np.uint32)),'hit counter/result mismatch'
   is_native=m['mode']=='amd-brixelizer-native';issues=[]
   if is_native:
    assert m.get('frozen') is True and m['stats']['nativeUpdateMs']==0,'not frozen'
    history=m.get('stability',[]);assert history and history[-1]['equalOutputChecks']>=5,'insufficient stability output checks'
    gate=m.get('freezeGate')
    if gate:
     assert gate['triggerFrame']>=160 and gate['equalStatFrames']>=64 and gate['equalOutputChecks']>=5,'invalid gate'
     assert sha((folder/'freeze-gate.bin').read_bytes())==gate['preFreezeSha256']==gate['lastIntervalSha256']==gate['frozenPrimarySha256'],'freeze gate equality mismatch'
     assert sha((folder/'frozen-primary.bin').read_bytes())==gate['preFreezeSha256'],'frozen primary SHA mismatch'
     assert len(gate['key'])==2,'missing trigger key'
    else:issues.append('Historical capture lacks recorded trigger frame and final pre-freeze SHA; allocation gate cannot be independently verified. Do not infer exact stable-field identity across processes.')
   schema=native if is_native else snap;counters={name:dist(x[:,i]) for i,name in schema.items()}
   counters['hierarchy_visits']=dist(x[:,1].astype(np.uint64)+x[:,2]+x[:,3])
   hierarchy=x[:,4].astype(np.uint64)+x[:,5]+x[:,6]+(x[:,14] if is_native else 1)
   local=np.zeros(len(x),dtype=np.uint64) if is_native else x[:,8].astype(np.uint64)
   counters['hierarchy_aabb_tests']=dist(hierarchy);counters['local_clip_aabb_tests']=dist(local);counters['total_aabb_tests']=dist(hierarchy+local)
   assert counters['total_aabb_tests']['sum']==counters['hierarchy_aabb_tests']['sum']+counters['local_clip_aabb_tests']['sum']
   if is_native:
    assert np.all(x[:,13]>=x[:,11]);counters['uninitialized_brick_cascade_transitions']=dist(x[:,13]-x[:,11]);counters['budget_affected_final_misses']=dist(((x[:,11]>0)&(x[:,21]>0)).astype(np.uint32))
   else:
    assert np.all(x[:,8]>=x[:,9]);counters['query_without_mask_load']=dist(x[:,8]-x[:,9])
   diffuse=load=='diffuse' or load.startswith('diffuse secondary');zero=int(np.count_nonzero((output[active,0]==0)&(output[active,2]>0)))
   if diffuse:issues.append('INVALID/DEGENERATE secondary: near-surface t=0 self-hits; not valid GI workload or attribution evidence.')
   results.append({'capture':folder.name,'load':load,'mode':m['mode'],'resolution':res,'pixels':count,'activeRays':int(active.sum()),'inactivePixels':int((~active).sum()),'byteValidation':'verified','freezeEvidence':'unverified' if is_native and not m.get('freezeGate') else 'verified' if is_native else 'not applicable','workloadValidity':'invalid/degenerate' if diffuse else 'primary','limitations':issues,'tZeroHitCount':zero,'tZeroPercentActive':zero/len(x)*100,'sha256':sha(reference),'counterSchema':schema,'counters':counters})
  except (AssertionError,OSError,ValueError,KeyError) as e:failures.append({'capture':folder.name,'load':load,'status':'invalid capture excluded','error':str(e)})
summary={'performanceClaim':False,'captures':results,'failedOrIncomplete':failures,'limitations':['Native eighth nonhit sample events only upper-bound 8-step truncation.','Native budget breaks transition cascades, not final misses.','Sponza primary and secondary are separate processes/fields, not same-field A/B; live-check versus official hashes may differ. Only square-native --both reuses a frozen field.','Historical native freeze-trigger evidence missing: reported separately as unverified, never fabricated.','DEVICE_REMOVED surfaced during first frame; root cause unknown, not established as tracing, memory pressure or TDR.','Secondary captures invalid/degenerate and excluded from GI attribution.','Snap total AABB equals hierarchy (including volume) plus local clip (slot8).']}
(a.input/'workload-summary.json').write_text(json.dumps(summary,indent=2))
for r in results:
 if r['resolution']==[1920,1080]:
  c=r['counters'];print(r['capture'],r['load'],'hierAABB',c['hierarchy_aabb_tests']['mean'],'clipAABB',c['local_clip_aabb_tests']['mean'],'total',c['total_aabb_tests']['mean'],'t0%',r['tZeroPercentActive'],r['workloadValidity'])
print('validated captures',len(results),'failed/incomplete',len(failures))
if any(f['status']=='invalid capture excluded' for f in failures):raise SystemExit(1)
