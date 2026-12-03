"""SPDX-License-Identifier: MIT. Strict r4 raw-evidence validation; legacy r3 is forbidden."""
import argparse,array,hashlib,json,math,statistics
from pathlib import Path
REVISION='global-bdf-comparison-r4'
ALGS=['bdf-global','sdf-global-reference']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def validate_status(directory,protocol_hash,revision=REVISION):
 p=Path(directory);s=json.loads((p/'process-status.json').read_text());q=json.loads((p/'quality.json').read_text())
 assert s['revision']==q['revision']==revision==REVISION,'revision mismatch'
 assert s['protocolSha256']==q['protocolSha256']==protocol_hash,'protocol mismatch'
 assert s['qualityPass']==q['pass'],'status quality mismatch'
 assert s['timingValid']==q['pass'],'invalid timing status'
 assert (p/'timings.json').exists()==s['timingValid'],'timing file/status mismatch'
 return s,q

def read_raw(path,pixels):
 raw=path.read_bytes();assert len(raw)==pixels*16,'raw length';v=array.array('f');v.frombytes(raw);assert all(map(math.isfinite,v)),'nonfinite raw'
 for i in range(0,len(v),4):
  assert v[i]>=0 and v[i+1]>=0 and v[i+1]==int(v[i+1]),'depth/visits'
  assert v[i+2] in (0,1),'hit binary';assert v[i+3]>=0 and v[i+3]==int(v[i+3]) and int(v[i+3])&~31==0,'flags'
 return v,hashlib.sha256(raw).hexdigest()

def validate_process(p,protocol,protocol_hash):
 status,q=validate_status(p,protocol_hash);assert q['thresholds']=={'extraFNFP':0,'p99Delta':.1,'maxDelta':.25,'badFlags':0}
 h=q['h'];assert math.isfinite(h) and h>0,'h'
 captures={};hashes={};pixels=math.prod(protocol['resolution'])
 for alg in ALGS+['hwrt']:captures[alg],hashes[alg]=read_raw(p/(alg+'-quality.bin'),pixels)
 assert hashes==q['hashes'],'quality raw hash'
 truth=captures['hwrt'];b=captures[ALGS[0]];s=captures[ALGS[1]];bad=extra=0;delta=[];metrics={}
 for alg in ALGS:
  v=captures[alg];fn=fp=fail=0;errors=[]
  for i in range(0,len(v),4):
   vh=bool(v[i+2]);th=bool(truth[i+2]);fn+=int(not vh and th);fp+=int(vh and not th);fail+=int(bool(int(v[i+3])&23))
   if vh and th:errors.append(abs(v[i]-truth[i]))
  bad+=fail;metrics[alg]={'FN':fn,'FP':fp,'badFlags1234or16':fail,'truthHits':sum(bool(x) for x in truth[2::4]),'rays':pixels,'maxAbsoluteDepthError':max(errors,default=0)}
 for i in range(0,len(b),4):
  th=bool(truth[i+2]);bh=bool(b[i+2]);sh=bool(s[i+2]);extra+=int((bh!=th) and (sh==th))
  if th and bh and sh:delta.append(max(0,abs(b[i]-truth[i])-abs(s[i]-truth[i]))/h)
 delta.sort();p99=delta[math.ceil(.99*len(delta))-1] if delta else None;maximum=max(delta,default=None)
 passed=bool(bad==0 and extra==0 and delta and p99<=.1 and maximum<=.25)
 assert metrics==q['metrics'] and extra==q['BDFExtraFNFP'] and len(delta)==q['pairedRays'] and p99==q['p99Delta'] and maximum==q['maxDelta'] and passed==q['pass'],'recomputed quality mismatch'
 result={'path':str(p),'qualityPass':passed,'metrics':metrics,'p99Delta':p99,'maxDelta':maximum,'timingValid':status['timingValid']}
 if not passed:return result
 t=json.loads((p/'timings.json').read_text());assert t['revision']==REVISION and t['protocolSha256']==protocol_hash and t['quality']==q
 assert t['grid']['globalActualCell']==h and abs(t['grid']['cellSize']-.2)<1e-6
 build=t['grid']['buildCount'];medians={}
 for alg in ALGS:
  _,before=read_raw(p/(alg+'-before-timing.bin'),pixels);_,after=read_raw(p/(alg+'-after-timing.bin'),pixels)
  assert before==after==hashes[alg]==t['before'][alg]==t['after'][alg],'output changed'
  samples=t['samples'][alg];assert len(samples)==100 and {(r['block'],r['frame']) for r in samples}=={(b,f) for b in range(10) for f in range(10)},'sample block layout'
  assert all(math.isfinite(r['traceMs']) and r['traceMs']>0 and r['buildCount']==build for r in samples),'sample invalid'
  medians[alg]=statistics.median(r['traceMs'] for r in samples)
 result['traceMedianMs']=medians;return result

def analyze(directory):
 out=Path(directory).resolve();assert out.name!='comparison-r3' and 'comparison-r3' not in out.parts,'legacy r3 forbidden'
 protocol=json.loads((out/'protocol.json').read_text());assert protocol['revision']==REVISION,'revision mismatch';ph=sha(out/'protocol.json')
 assert all(sha(Path(p))==h for p,h in protocol['fingerprints'].items()),'frozen hash mismatch'
 records=[]
 for config in sorted(out.glob('*-*.json')):
  cfg=json.loads(config.read_text())
  if 'output' not in cfg:continue
  assert cfg['revision']==REVISION and cfg['protocolSha256']==ph
  records.append(validate_process(Path(cfg['output']),protocol,ph))
 assert len(records)==12,'incomplete matrix'
 return {'revision':REVISION,'protocolSha256':ph,'records':records,'note':'descriptive process medians only; quality failures excluded; no significance or texture-hash claim'}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True);args=ap.parse_args();summary=analyze(args.input);(args.input/'summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
