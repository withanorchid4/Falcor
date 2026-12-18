"""Validate the native permutation switch against saved PT; no new PT work."""
from pathlib import Path
import os,sys,json,runpy,traceback
if os.environ.get('FG_PT_PYTHON_PATH'):sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *
ROOT=Path(__file__).resolve().parents[2];REF=ROOT/'build/worldcache-fg-pt-brightness-01'
OUT=Path(os.environ['FG_PT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
Y=np.array([.2126,.7152,.0722]);records=[]
class NoRegister:
    def addGraph(self,g):pass
try:
    m.resizeFrameBuffer(640,360);m.profiler.enabled=False
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    configure=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='helper')['configure_scene']
    views=json.loads((REF/'complete.json').read_text())['views']
    for view in reversed(views):
        data=dict(np.load(REF/('comparison-'+view['name']+'.npz')));mask=data['mask'];pt=data['PT']
        direct=np.load(REF/(view['name']+'-KajiyaRTDGI.npz'));primary=direct['color']-direct['indirect'];ptIndirect=pt-primary
        for permutations,ao in ((True,True),(False,True),(False,False)):
            tag=view['name']+'-permutations%d-ao%d'%(permutations,ao)
            g=factory(backend='wc',comparison_mode='KajiyaRTDGI');g.updatePass('Visibility',{'adjustShadingNormals':True})
            p=g.getPass('GI');p.set_properties({'kajiyaRTDGIAO':ao,'kajiyaRTDGITemporalPermutations':permutations})
            for ch in ('GI.indirect','Visibility.posW'):g.markOutput(ch)
            m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
            configure(m,{'sun_override':'Atrium Sun'});c=m.scene.camera
            c.position=float3(*view['position']);c.target=float3(*view['target']);c.up=float3(0,1,0)
            c.focalLength=view['focal'];c.frameHeight=24.;c.animated=False
            for _ in range(4096):renderFrame()
            def read():return np.asarray(g.get_output('GI.indirect').to_numpy())[...,:3].copy().astype(np.float64)
            total=0.;square=0.;difference=0.;previous=None;frameMeans=[]
            for _ in range(96):
                renderFrame();value=read();assert np.isfinite(value).all()
                total=total+value;square=square+value*value;frameMeans.append(float((value@Y)[mask].mean()))
                if previous is not None:difference=difference+(value-previous)**2
                previous=value
            mean=total/96;variance=np.maximum(square/96-mean*mean,0)
            assert np.max(np.linalg.norm(np.asarray(g.get_output('Visibility.posW').to_numpy())[...,:3]-direct['position'],axis=-1)[mask])<1e-4
            np.savez_compressed(OUT/(tag+'.npz'),indirect=mean,variance=variance)
            row={'view':view['name'],'permutations':permutations,'AO':ao,'sampleFrames':96,
                 'indirectMean':float((mean@Y)[mask].mean()),'indirectOverPT':float((mean@Y)[mask].mean()/(ptIndirect@Y)[mask].mean()),
                 'MAELuminance':float(abs((mean-ptIndirect)@Y)[mask].mean()),
                 'rgbTemporalDifferenceRMS':float(np.sqrt((difference/95)[mask].mean())),
                 'rgbTemporalStd':float(np.sqrt(variance[mask].mean())),'frameMeans':frameMeans,'properties':dict(p.properties),'stats':dict(p.stats)}
            assert row['stats']['kajiyaRTDGITemporalPermutations']==permutations
            # No resource readbacks/atomics inside timing captures.
            m.profiler.enabled=True
            for _ in range(8):renderFrame()
            row['timingFiles']=[]
            for repeat in range(3):
                m.profiler.start_capture()
                for _ in range(257):renderFrame()
                capture=m.profiler.end_capture();assert capture['frame_count']==256
                name=tag+'-timing%d.json'%repeat;(OUT/name).write_text(json.dumps(capture));row['timingFiles'].append(name)
            m.profiler.enabled=False
            if view['name']=='indirect-wall':
                for frame in range(32):
                    shift=.3*np.sin(np.pi*frame/31);offset=float3(float(shift),0,0)
                    c.position=float3(*view['position'])+offset;c.target=float3(*view['target'])+offset;renderFrame()
                c.position=float3(*view['position']);c.target=float3(*view['target'])
                recovery=[]
                for frame in range(128):
                    renderFrame()
                    if frame in (0,7,31,63,127):recovery.append({'frame':frame+1,'indirectMean':float((read()@Y)[mask].mean())})
                row['cameraReturnRecovery']=recovery
                # Explicit live-toggle/serialization checks; do not reset the cache.
                before=dict(p.stats);p.set_properties({'kajiyaRTDGITemporalPermutations':not permutations});renderFrame();after=dict(p.stats)
                assert after['kajiyaRTDGIResetCount']>before['kajiyaRTDGIResetCount']
                assert after['gatherMethodEpoch']>before['gatherMethodEpoch']
                assert after['worldCacheUpdates']>=before['worldCacheUpdates']
                assert bool(p.properties['kajiyaRTDGITemporalPermutations'])!=permutations
                row['liveToggleChecked']=True
            records.append(row);(OUT/'progress.json').write_text(json.dumps(records,indent=2));m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps({'records':records,'additionalPTSeconds':0},indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
