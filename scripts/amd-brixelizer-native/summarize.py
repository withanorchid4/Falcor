"""Archive native sample captures and raw GPU-marker timings."""
import hashlib,json,shutil,subprocess
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
SDK=ROOT/'build/amd-native/FidelityFX-SDK'

def dist(v):return dict(samples=len(v),median_ms=float(np.median(v)),p95_ms=float(np.quantile(v,.95)),min_ms=min(v),max_ms=max(v))
def main():
    image_dir=ROOT/'实验报告/图片';image_dir.mkdir(exist_ok=True)
    captures={'gi-brick-0.2':'AMD原生Brixelizer_Sponza_GI.jpg','direct-brick-0.2':'AMD原生Brixelizer_Sponza_直接光.jpg',
              'normal-brick-0.2':'AMD原生Brixelizer_Sponza_SDF法线.jpg','diffuse-brick-0.2':'AMD原生Brixelizer_Sponza_Diffuse.jpg',
              'specular-brick-0.2':'AMD原生Brixelizer_Sponza_Specular.jpg','normal-single-brick-1.4':'AMD原生Brixelizer_Sponza_单级联粗网格.jpg',
              'trace-single-strict-brick-1.4':'AMD原生Brixelizer_Sponza_收紧容差诊断.jpg'}
    cases=[]
    old=json.loads((ROOT/'实验报告/数据/Falcor_Brixelizer追踪对比.json').read_text(encoding='utf-8'))
    baseline=next(c for c in old['cases'] if c['scene']=='sponza' and c['cell']==.2)
    bounds=json.loads((ROOT/'实验报告/数据/ROMA对比.json').read_text(encoding='utf-8'))['cases'][0]['report']['scene_bounds']
    for folder in sorted((SDK.parent/'results').iterdir()):
        if not folder.is_dir():continue
        files=list(folder.glob('*-perf-*.json'))
        if not files:continue
        raw=json.loads(max(files,key=lambda p:p.stat().st_mtime).read_text())
        if 'NativeRawGpuLabelsMs' not in raw:continue
        config=json.loads((folder/'sample-config.json').read_text())['FidelityFX Brixelizer GI']
        c=dict(name=folder.name,config=config,raw=raw,frame=dist(raw['NativeWholeFrameGpuMs']),labels={k:dist(v) for k,v in raw['NativeRawGpuLabelsMs'].items()},speed_comparison_valid='strict' not in folder.name)
        if 'strict' in folder.name:c['invalid_reason']='Tight solve threshold produces many miss-heatmap pixels with the unchanged native iteration budget; diagnostic only'
        assert raw['GPU']=='NVIDIA GeForce RTX 5070' and raw['RenderResolution']==[1920,1080]
        log=(folder/'Cauldron.log').read_text(errors='replace');assert '[Error]' not in log and 'commencing benchmark' in log,folder
        context=folder/'native-context.json'
        if context.exists():
            c['context']=json.loads(context.read_text());cascade=c['context']['cascades'][16]
            c['finest_cascade_covers_scene_aabb']=all(cascade['min'][a]<=bounds[0][a] and cascade['max'][a]>=bounds[1][a] for a in range(3))
            if c['context']['end_cascade']==0:assert c['finest_cascade_covers_scene_aabb'] and cascade['initialized']==1
        if folder.name in captures:
            source=max(folder.glob('*.jpg'),key=lambda p:p.stat().st_mtime);target=image_dir/captures[folder.name];shutil.copyfile(source,target)
            c['capture']=str(target.relative_to(ROOT)).replace('\\','/');c['capture_sha256']=hashlib.sha256(target.read_bytes()).hexdigest()
        cases.append(c)
    changed=subprocess.check_output(['git','diff','--name-only'],cwd=SDK,text=True).splitlines()
    assert all(p.startswith(('framework/cauldron/framework/src/core/','samples/brixelizergi/')) for p in changed)
    assert subprocess.run(['git','diff','--quiet','HEAD','--','sdk'],cwd=SDK).returncode==0,'SDK core was modified'
    result=dict(sdk_core_unmodified=True,native_hit_validation='Visual diagnostics only; no per-ray HWRT-reference validation',date='2026-11-25',repository='https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK',tag='v1.1.4',
        commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=SDK,text=True).strip(),
        build='ReleaseDX12; Windows SDK 10.0.26100; VS2022 MSVC; SDK and Brixelizer GI sample built locally',
        warmup_after_content_ready=120,frames=240,scene='Current media/Sponza/Sponza.gltf; descriptor adds the existing experiment camera; geometry and textures unchanged',
        timing='Raw unfiltered GPU markers; NativeWholeFrameGpuMs uses the profiler frame ticks. Stock GPUTime incorrectly describes the first marker, not a whole frame.',
        modifications=changed,support_media=json.loads((SDK.parent/'support-media.json').read_text()),cases=cases,
        previous_falcor=dict(scene='sponza',cell=.2,modes={k:{a:v[a] for a in ('traceMs','visualizeMs','steadyPassMs')} for k,v in baseline['modes'].items()}),
        code_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.iterdir() if p.is_file()})
    output=ROOT/'实验报告/数据/AMD原生Brixelizer_Sponza.json';output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(output)
if __name__=='__main__':main()
