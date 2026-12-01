"""Sequential ABBA GPU benchmark; does not alter existing persistent-cache tests."""
from pathlib import Path
import argparse, subprocess, os, json, statistics, hashlib
ROOT=Path(__file__).resolve().parents[2]
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--scene',choices=['sponza','emerald'],default='sponza')
    ap.add_argument('--batch',action='store_true'); ap.add_argument('--persistent',action='store_true')
    ap.add_argument('--warmup',type=int,default=256); ap.add_argument('--timing',type=int,default=256)
    ap.add_argument('--quality-frames',type=int,default=512); ap.add_argument('--smoke',action='store_true')
    a=ap.parse_args(); out=a.output.resolve(); out.mkdir(parents=True,exist_ok=False)
    exe=ROOT/'build/windows-vs2022/bin/Release/Mogwai.exe'
    manifest={'gpu':subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip(),
              'sources':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                 list((ROOT/'Source/RenderPasses/RTXGIDDGI').glob('WorldRadianceCache*')) +
                 [ROOT/'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.cpp', ROOT/'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.h']},
              'binaries':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                 [exe,exe.parent/'plugins/RTXGIDDGI.dll']},
              'deployedShaders':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                 (exe.parent/'shaders/RenderPasses/RTXGIDDGI').glob('WorldRadianceCache*')},'runs':[]}
    results=[]
    for i,fast in enumerate([False,True] if a.smoke else [False,True,True,False]):
        target=out/f"{i}-{'fast' if fast else 'baseline'}"
        target.mkdir()
        case={'fast':fast,'scene':a.scene,'batch':a.batch,'persistent':a.persistent,
              'warmup':32 if a.smoke else a.warmup,'timing':32 if a.smoke else a.timing,
              'quality':i<2,'qualityFrames':16 if a.smoke else a.quality_frames}
        env=os.environ.copy(); env.update(WRC_FAST_OUTPUT=str(target),WRC_FAST_CASE=json.dumps(case),FALCOR_MEDIA_FOLDERS=str(ROOT/'media'))
        cmd=[str(exe),'--headless','--device-type','d3d12','--script',str(ROOT/'tests/ddgi/wrc_fastpath_benchmark.py'),
             '--width','320' if a.smoke else '1920','--height','240' if a.smoke else '1080','--logfile',str(target/'mogwai.log')]
        print('Running',target.name,flush=True)
        with (target/'console.log').open('w',encoding='utf-8') as f:
            r=subprocess.run(cmd,cwd=exe.parent,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=1800)
        manifest['runs'].append({'case':case,'command':cmd,'exitCode':r.returncode})
        (out/'run.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        if r.returncode or not (target/'complete.json').exists(): raise RuntimeError(str(target))
        ev=json.loads((target/'timing.json').read_text())['events']
        timings={k:statistics.median(v['records'][4:]) for k,v in ev.items() if k.endswith('/gpu_time') and len(v['records'])>4}
        results.append({'fast':fast,'directory':str(target),'gpu_ms':timings})
        (out/'summary.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
        print('Passed',target.name,flush=True)
    for fast in [False,True]:
        selected=[r for r in results if r['fast']==fast]
        for key in selected[0]['gpu_ms']:
            if any(key.endswith(x+'/gpu_time') for x in ['execute()','ProbeUpdate','WRCTrace','WRCBuild','WRCGather']):
                print(fast,key,statistics.mean(r['gpu_ms'][key] for r in selected),flush=True)
if __name__=='__main__': main()
