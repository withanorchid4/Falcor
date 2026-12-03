"""SPDX-License-Identifier: MIT. r3 fixed protocol runner; refuses existing archive, no core edits."""
import argparse,hashlib,json,os,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def execute(out,configs,frozen,exe,script):
 for cfg in configs:
  assert all(sha(Path(p))==h for p,h in frozen.items()),'Frozen source/runtime/input changed'
  log=out/(cfg.stem+'-stdout.log')
  with log.open('w') as f:subprocess.run([str(exe),'--headless','--script',str(script),'--logfile',str(out/(cfg.stem+'-falcor.log'))],cwd=out,env=dict(os.environ,GLOBAL_BDF_COMPARE_CONFIG=str(cfg)),stdout=f,stderr=subprocess.STDOUT,timeout=900,check=True)
  assert all(sha(Path(p))==h for p,h in frozen.items()),'Frozen source/runtime/input changed'
  result=Path(json.loads(cfg.read_text())['output'])
  from analyze_global_bdf_compare import validate_status
  status,quality=validate_status(result,sha(out/'protocol.json'))
  print(cfg.stem,'QUALITY_PASS' if status['qualityPass'] else 'QUALITY_FAIL_NO_TIMING',flush=True)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true');ap.add_argument('--execute-prepared',action='store_true');ap.add_argument('--output',type=Path,default=ROOT/'build/global-bdf-1201/comparison-r4');args=ap.parse_args();out=args.output.resolve()
 if args.execute_prepared:
  protocol=json.loads((out/'protocol.json').read_text());assert protocol['revision']=='global-bdf-comparison-r4'
  configs=[out/f'{name}-{i}.json' for name in ['box','concave-L','sphere-mesh','two-near-boxes'] for i in range(3)]
  for cfg in configs:assert json.loads(cfg.read_text())['protocolSha256']==sha(out/'protocol.json')
  execute(out,configs,protocol['fingerprints'],ROOT/'build/global-bdf-1201/r2/runtime/Mogwai.exe',ROOT/'scripts/falcor-traversal/global_bdf_compare.py');return
 if out.exists():raise FileExistsError(out)
 out.mkdir();base=ROOT/'build/global-bdf-1201';exe=base/'r2/runtime/Mogwai.exe';script=ROOT/'scripts/falcor-traversal/global_bdf_compare.py'
 sources=[p for p in (ROOT/'Source/RenderPasses/RayTraversalExperiment').iterdir() if p.is_file()]+[exe,exe.parent/'plugins/RayTraversalExperiment.dll',script,Path(__file__).resolve(),ROOT/'scripts/falcor-traversal/analyze_global_bdf_compare.py']
 frozen={str(p):sha(p) for p in sources};cases={'box':ROOT/'scripts/scenes/BrickRomaSnapQA.pyscene','concave-L':base/'prototype/concave-L.obj','sphere-mesh':base/'prototype/sphere-mesh.obj'}
 # Keep a fixed two-box input, separated by 0.1 in x. Identity instances, no ambiguous boolean operations.
 scene=out/'two-boxes.pyscene';scene.write_text("from falcor import *\nb=sceneBuilder\nmat=StandardMaterial('TwoBoxes')\nfor x in (-.525,.525):\n mesh=b.addTriangleMesh(TriangleMesh.createCube(float3(.95,2,2)),mat)\n node=b.addNode('Box',Transform(translation=float3(x,0,0)))\n b.addMeshInstance(mesh,node)\nc=Camera('Camera');c.position=float3(0,0,8);c.target=float3(0,0,0);b.addCamera(c)\n")
 cases['two-near-boxes']=scene
 frozen.update({str(p):sha(p) for p in cases.values()})
 protocol={'revision':'global-bdf-comparison-r4','resolution':[1920,1080],'grid':128,'format':'R16Float','globalStrict':False,'epsilonOverH':.01,'budget':512,'camera':{'position':[0,0,8],'target':[0,0,0],'up':[0,1,0],'lens':'scene default recorded before QA; not tuned'},'processes':3,'warmupPerMode':30,'switchDiscard':3,'blocks':10,'samplesPerBlockPerMode':10,'quality':{'badFlagsMask':23,'BDFExtraFNFP':0,'p99PositivePairedErrorIncrementOverH':.1,'maxPositivePairedErrorIncrementOverH':.25},'fingerprints':frozen,'fieldTextureHash':'not obtained; mesh/pipeline/output hashes only, run-local observable stability; no cross-process field bitwise claim','timing':'sync GPU trace only, visualization/diagnostic off; joint CPU build separate excludes export/readback/upload','scope':'primary only, 4 manually generated whitelist static closed meshes; not GI/dynamic/complex scenes'}
 (out/'protocol.json').write_text(json.dumps(protocol,indent=2));print('PROTOCOL_SHA256',sha(out/'protocol.json'),flush=True)
 configs=[]
 for name,path in cases.items():
  for process in range(3):
   cfg={'revision':protocol['revision'],'protocolSha256':sha(out/'protocol.json'),'protocol':str(out/'protocol.json'),'scene':str(path),'process':process,'output':str(out/name/f'process-{process}')};file=out/f'{name}-{process}.json';file.write_text(json.dumps(cfg,indent=2));configs.append(file)
 if not args.run:print('PREPARED_ONLY',out);return
 execute(out,configs,frozen,exe,script)
if __name__=='__main__':main()
