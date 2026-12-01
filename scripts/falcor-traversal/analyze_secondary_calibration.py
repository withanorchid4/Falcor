"""v1 fixed correctness gates; never reads timing/workload counters."""
import json,hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'build/traversal-investigation-1201/01-workload/secondary-v1-calibration'
def sha(b):return hashlib.sha256(b).hexdigest()
for mode in ['generate','amd-brixelizer-native','aabb-roma-brick-snap16']:
 complete=json.loads((base/mode/'complete.json').read_text());assert complete['complete'] is True and complete['mode']==mode
native=base/'amd-brixelizer-native';gate=json.loads((native/'freeze.json').read_text())
assert gate['triggerFrame']>=160 and gate['equalStatFrames']>=64 and gate['equalOutputChecks']>=5 and len(gate['key'])==2
assert gate['lastIntervalSha256']==gate['preFreezeSha256']==gate['frozenPrimarySha256']==sha((native/'primary.bin').read_bytes())==sha((native/'frozen-primary.bin').read_bytes())
reference=np.fromfile(base/'generate/0/fixture.bin',dtype='<u4').reshape(-1,16,4)
rows=[]
for index in range(5):
 folder=base/'generate'/str(index);m=json.loads((folder/'manifest.json').read_text());fb=(folder/'fixture.bin').read_bytes();rb=(folder/'rays.bin').read_bytes();assert hashlib.sha256(fb).hexdigest()==m['fixtureSha256'] and hashlib.sha256(rb).hexdigest()==m['raysSha256']
 f=np.frombuffer(fb,dtype='<f4').reshape(-1,16,4);u=np.frombuffer(fb,dtype='<u4').reshape(-1,16,4);r=np.frombuffer(rb,dtype='<f4').reshape(-1,3,4)
 assert len(f)==14400 and len(r)==14400
 # IDs are integer bit patterns, excluded from floating-point finite validation.
 assert np.all(np.isfinite(f[:,[0,1,2,3,5,6,8,10,12,13,15],:])) and np.all(np.isfinite(r))
 active=f[:,0,3]==1;assert np.all((f[:,0,3]==0)|active);assert np.all(r[~active]==0)
 assert np.all(r[active,1,3]==np.float32(.0001)) and np.all(r[active,2,0]==10000)
 assert np.allclose(np.linalg.norm(f[active,1,:3],axis=1),1,atol=1e-5) and np.all(np.sum(f[active,1,:3]*f[active,3,:3],axis=1)<=1e-5)
 flags=u[:,14,0];n=active.sum();valid=active&((flags&1)==0);escape=active&((flags&2)!=0);changed=active&((flags&4)!=0);safe=active&(flags==0)
 assert np.array_equal(u[:,[0,1,3,4,5],:],reference[:,[0,1,3,4,5],:]),'recomputed common surface content changed'
 assert np.array_equal(u[:,2,:3],reference[:,2,:3]),'shared direction changed'
 oh=f[:,8,1]>0;sh=f[:,10,1]>0;remote=active&((oh&(f[:,8,0]>.7))|(sh&(f[:,10,0]>.7)))
 idchanged=np.any(u[:,9,:3]!=u[:,11,:3],axis=1)&oh&sh
 def idhist(slot,mask):
  keys,counts=np.unique(u[mask,slot,:3],axis=0,return_counts=True)
  return {','.join(map(str,k)):int(c) for k,c in zip(keys,counts)}
 row={'unsafeUnionCount':int((active&~safe).sum()),'commonContentIdentical':True,'remoteSubsetCount':int(remote.sum()),'remoteHitStatusChanged':int((remote&(oh!=sh)).sum()),'remoteIdChanged':int((remote&idchanged).sum()),'remotePositionChangedOver02':int((remote&oh&sh&(np.linalg.norm(f[:,12,:3]-f[:,13,:3],axis=1)>.02)).sum()),'remoteOriginalIdHistogram':idhist(9,remote&oh),'remoteShiftedIdHistogram':idhist(11,remote&sh),'candidate':index,'offset':m['offset'],'active':int(n),'normalRetention':float(valid.sum()/n),'escapeUnsafe':float(escape.sum()/n),'nearChangedUnsafe':float(changed.sum()/n),'safeRetention':float(safe.sum()/n),'inputShaVerified':True}
 row['geometryPass']=row['normalRetention']>=.999 and row['escapeUnsafe']<=.001 and row['nearChangedUnsafe']<=.01 and row['safeRetention']>=.99
 row['software']={}
 for mode in ['amd-brixelizer-native','aabb-roma-brick-snap16']:
  path=base/mode/(str(index)+'-result.bin')
  local=(base/mode/(str(index)+'-rays.bin')).read_bytes();uploaded=(base/mode/(str(index)+'-rays.bin.upload-readback')).read_bytes()
  assert local==uploaded==rb and sha(local)==m['raysSha256'],'shared/local/upload byte mismatch'
  data=path.read_bytes();assert len(data)==len(f)*16 and data==(base/mode/(str(index)+'-repeat.bin')).read_bytes()
  out=np.frombuffer(data,dtype='<f4').reshape(-1,4);assert np.all(np.isfinite(out)) and np.all((out[:,2]==0)|(out[:,2]==1));assert np.all(out[~active]==0)
  hit=out[:,2]==1;assert np.all(out[hit,0]>=np.float32(.0001)) and np.all(out[hit,0]<=10000)
  true_near=(f[:,10,1]>0)&(f[:,10,0]<=.02)
  suspect=hit&(out[:,0]<=np.float32(.0001))&~true_near
  d={'suspectFullRate':float((suspect&active).sum()/n),'suspectFullCount':int((suspect&active).sum()),'suspectSafeCount':int((suspect&safe).sum()),'safeCount':int(safe.sum()),'suspectSafeRate':float((suspect&safe).sum()/safe.sum()),'tZeroSafeRate':float(((out[:,0]==0)&hit&safe).sum()/safe.sum()),'nearHitDisagreementFullRate':float(((hit&(out[:,0]<=.02))!=true_near)[active].mean())};d['pass']=d['suspectSafeRate']<=.01 and d['tZeroSafeRate']<=.01;row['software'][mode]=d
 row['completePass']=row['geometryPass'] and len(row['software'])==2 and all(v['pass'] for v in row['software'].values());rows.append(row)
summary={'preregister':'secondary-preregister-v1.md','candidates':rows,'selected':next((r['candidate'] for r in rows if r['completePass']),None),'blockedGeometryAll':not any(r['geometryPass'] for r in rows),'status':'blocked' if all(len(r['software'])==2 for r in rows) and not any(r['completePass'] for r in rows) else 'incomplete or candidate selected'}
(base/'correctness-summary-review-final.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
