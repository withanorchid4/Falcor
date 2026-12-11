"""AO ablation and unfiltered per-pixel control using existing PT references."""
from pathlib import Path
import os,sys,json,runpy,time,traceback
if os.environ.get('FG_PT_PYTHON_PATH'):sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_PT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
REFERENCE=ROOT/'build/worldcache-fg-pt-brightness-01'
Y=np.array([.2126,.7152,.0722]);records=[]
class NoRegister:
    def addGraph(self,g):pass
try:
    m.resizeFrameBuffer(640,360);m.profiler.enabled=False
    fg=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    traditional=runpy.run_path(str(ROOT/'scripts/DDGIAccumulated.py'),init_globals={'m':NoRegister()})['render_graph_DDGIAccumulated']
    configure=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='helper')['configure_scene']
    views=json.loads((REFERENCE/'complete.json').read_text())['views']
    for view in reversed(views):
        ref=dict(np.load(REFERENCE/('comparison-'+view['name']+'.npz')));mask=ref['mask']
        for mode in ('KajiyaRTDGI','LumenScreenProbeGather','Traditional'):
            g=traditional('full',world_cache=True,pass_name='GI') if mode=='Traditional' else fg(backend='wc',comparison_mode=mode)
            g.updatePass('Visibility',{'adjustShadingNormals':True})
            p=g.getPass('GI');p.set_properties({'gatherLightingMode':'CommonCache','commonCacheGather':True,
                'gatherDiffuse':True,'gatherSpecular':False,'kajiyaRTDGIAO':False,'lumenScreenProbeAO':False,'useRTXDI':False})
            for ch in ('GI.color','GI.indirect','Visibility.posW','Visibility.normW'):g.markOutput(ch)
            m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
            configure(m,{'sun_override':'Atrium Sun'});c=m.scene.camera
            c.position=float3(*view['position']);c.target=float3(*view['target']);c.up=float3(0,1,0)
            c.focalLength=view['focal'];c.frameHeight=24.;c.animated=False
            def read(ch):return np.asarray(g.get_output(ch).to_numpy())[...,:3].astype(np.float64).copy()
            rendered=0;checks=[];previous=None;t=time.perf_counter()
            for target in (512,1024,2048,4096):
                while rendered<target:renderFrame();rendered+=1
                means=[]
                for _ in range(16):
                    renderFrame();rendered+=1;means.append(float((read('GI.indirect')@Y)[mask].mean()))
                current=float(np.mean(means));relative=abs(current-previous)/max(abs(previous),1e-8) if previous is not None else None
                checks.append({'frame':rendered,'indirectMean':current,'relativeChange':relative})
                if target>=1024 and relative<.01:break
                previous=current
            colors=[];indirects=[];frameMeans=[]
            for _ in range(128):
                renderFrame();color=read('GI.color');indirect=read('GI.indirect')
                colors.append(color.astype(np.float32));indirects.append(indirect.astype(np.float32));frameMeans.append(float((indirect@Y)[mask].mean()))
            color=np.mean(colors,axis=0,dtype=np.float64);indirect=np.mean(indirects,axis=0,dtype=np.float64)
            np.savez_compressed(OUT/(view['name']+'-'+mode+'.npz'),color=color,indirect=indirect,
                position=read('Visibility.posW'),normal=read('Visibility.normW'),frameMeans=frameMeans)
            r={'view':view['name'],'mode':mode,'AO':False,'warmupFrames':rendered,'warmupChecks':checks,
                'sampleFrames':128,'seconds':time.perf_counter()-t,'indirectMean':float((indirect@Y)[mask].mean()),
                'properties':dict(p.properties),'stats':dict(p.stats)}
            records.append(r);(OUT/'progress.json').write_text(json.dumps(records,indent=2));m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
