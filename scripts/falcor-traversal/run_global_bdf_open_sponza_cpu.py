"""CPU-only full Sponza control runner. Never starts GPU or changes production defaults."""
import argparse, hashlib, json, shutil, subprocess, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out', type=Path, default=ROOT/'build/global-bdf-open-sponza-1202/control-r1');ap.add_argument('--closed-ids',type=Path);ap.add_argument('--frozen-original-ids',type=Path);a=ap.parse_args()
    out=a.out.resolve();out.mkdir(parents=True, exist_ok=False)
    old=ROOT/'build/global-bdf-1201/sponza-zero-fix-test'
    raw=old/'full-scene-triangles-f64.bin'; source=ROOT/'scripts/falcor-traversal/global_bdf_open_sponza_cpu_qa.cpp'
    if sha(raw)!='2874c79003eb9e1c383edc2e8081622fbbf96a1ec0fd7db7e29dd92dbe23ba5a':raise RuntimeError('input fingerprint changed')
    if raw.stat().st_size!=262267*72:raise RuntimeError('incomplete input')
    shutil.copy2(raw,out/raw.name)
    for p in [source,source.with_name('global_bdf_open_cpu_qa.cpp'),source.with_name('global_bdf_open_sponza_fixed_field.h'),Path(__file__), ROOT/'Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h']:shutil.copy2(p,out/p.name)
    preflight=json.loads((old/'cpu-preflight.json').read_text(encoding='utf-8'))
    asset=Path(preflight['scene']);doc=json.loads(asset.read_text(encoding='utf-8'))
    report={'input':str(raw),'triangleCount':262267,'geometrySpace':preflight['topologyDiagnosticSpace'],'gpuRequested':False,'bdfTested':False,'closedMixedStatus':'separate deterministic routing feasibility pending','cellSpacing':.2,'rayProtocol':'512 uniformly indexed triangle centroids x 2 sides x long/short/grazing + fixed 32x32 camera; no result-dependent selection','maxGridN':512,'maxOccupancyTemporaryBytes':512**3,'expectedMemory':'under 1 GiB at cell .2; abort if grid exceeds 512','materials':[{'id':i,'name':m.get('name'),'alphaMode':m.get('alphaMode','OPAQUE'),'alphaCutoff':m.get('alphaCutoff',.5),'doubleSided':m.get('doubleSided',False)} for i,m in enumerate(doc.get('materials',[]))],'alphaSemantics':'all triangles retained as opaque two-sided obstacles; alpha textures never clipped; original opaque triangle GT, not visual material truth','fingerprints':{str(p):sha(p) for p in [raw,source,source.with_name('global_bdf_open_cpu_qa.cpp'),ROOT/'Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h',asset,asset.parent/'Sponza.bin',ROOT/'scripts/scenes/Sponza.pyscene',Path(__file__)]}}
    if a.frozen_original_ids:
        if not a.closed_ids:raise RuntimeError('frozen grid requires closed IDs')
        shutil.copy2(a.frozen_original_ids,out/'frozen-original-closed-ids-u32.bin')
        report['frozenOriginalIDs']={'path':str(a.frozen_original_ids.resolve()),'sha256':sha(a.frozen_original_ids)}
    if a.closed_ids:
        report['bdfRequested']=True
        report['bdfTested']=False  # Only a completed field/query summary can establish this.
        report['closedMixedStatus']='deterministic routing IDs supplied; field checks not yet executed'
        report['closedIDs']={'path':str(a.closed_ids.resolve()),'sha256':sha(a.closed_ids),'count':a.closed_ids.stat().st_size//4}
        shutil.copy2(a.closed_ids,out/'closed-triangle-ids-u32.bin')
    report['degenerateFixture']='fixed sampled zero-area triangle uses (0,1,0) fallback direction and nonzero edge or (1,0,0) fallback tangent; separately named, never claimed true normal/grazing'
    (out/'preflight.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    cmd=out/'compile.cmd';cmd.write_text('@echo off\ncall "C:\\Program Files\\Microsoft Visual Studio\\2022\\Community\\VC\\Auxiliary\\Build\\vcvars64.bat"\nif errorlevel 1 exit /b 1\ncl /nologo /std:c++17 /EHsc /O2 /W4 "'+str(source)+'" /Fe:"'+str(out/'sponza_cpu_qa.exe')+'" /Fo:"'+str(out/'sponza_cpu_qa.obj')+'" psapi.lib\n',encoding='utf-8')
    with (out/'compile.log').open('w',encoding='utf-8') as f:subprocess.run(['cmd.exe','/d','/c',str(cmd)],stdout=f,stderr=subprocess.STDOUT,check=True,cwd=ROOT)
    started=time.time()
    with (out/'run.log').open('w',encoding='utf-8') as f:r=subprocess.run([str(out/'sponza_cpu_qa.exe'),str(out/raw.name),str(out),'.2']+([str(a.closed_ids.resolve())] if a.closed_ids else [])+([str(a.frozen_original_ids.resolve())] if a.frozen_original_ids else []),stdout=f,stderr=subprocess.STDOUT,cwd=ROOT,timeout=600)
    (out/'exit.json').write_text(json.dumps({'exitCode':r.returncode,'wallSeconds':time.time()-started},indent=2),encoding='utf-8')
    manifest={p.name:{'bytes':p.stat().st_size,'sha256':sha(p)} for p in out.iterdir() if p.is_file()}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'output':str(out),'exitCode':r.returncode}))
    return r.returncode
if __name__=='__main__':raise SystemExit(main())
