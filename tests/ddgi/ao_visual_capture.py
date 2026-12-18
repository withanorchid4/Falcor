"""Matched AO screenshots with a frozen WorldCache; no PT or performance timing.

AO_VISUAL_ROOT points at a capture root containing jobs.json; AO_VISUAL_JOB
selects one job. Run each view in its own Mogwai process. NumPy cp310 can be
provided using FG_PT_PYTHON_PATH. Builders apply display transforms. Set AO_VISUAL_METHODS=1 to include the RTDGI Lumen alternative.
Set AO_VISUAL_PERMUTATIONS=1 for the RTDGI-only 2 x 3 experiment.
"""
from pathlib import Path
import os,sys,json,runpy,traceback,time
if os.environ.get('FG_PT_PYTHON_PATH'):
    sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
CAPTURE=Path(os.environ['AO_VISUAL_ROOT'])
JOB=next(j for j in json.loads((CAPTURE/'jobs.json').read_text(encoding='utf-8'))
         if j['id']==os.environ['AO_VISUAL_JOB'])
OUT=CAPTURE/JOB['id'];OUT.mkdir(exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
def vector(v):return [float(v.x),float(v.y),float(v.z)]
def read_output(name):return np.asarray(g.get_output(name).to_numpy()).astype(np.float32).copy()
def checkpoint(stage):
    (OUT/'progress.json').write_text(json.dumps({'stage':stage,'records':records},indent=2),encoding='utf-8')

sweep=os.environ.get('AO_VISUAL_PERMUTATIONS')=='1'
records=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),
        init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    g=factory(backend='wc',comparison_mode='KajiyaRTDGI' if sweep else 'LumenScreenProbeGather',lighting_mode='CommonCache')
    for channel in ('GI.color','GI.indirect','Visibility.posW','Visibility.normW'):g.markOutput(channel)
    m.resizeFrameBuffer(1280,720);m.profiler.enabled=False
    m.addGraph(g);m.setActiveGraph(g)
    m.loadScene(str(ROOT/'scripts/scenes'/(JOB['scene']+'.pyscene')))
    m.clock.pause();m.scene.animated=False
    if JOB.get('environment')=='disabled':
        settings=m.scene.renderSettings;settings.useEnvLight=False;m.scene.renderSettings=settings
        m.scene.envMap=None
    camera=m.scene.camera
    if 'camera' in JOB:
        pose=JOB['camera'];camera.position=float3(*pose['position']);camera.target=float3(*pose['target'])
        camera.up=float3(*pose.get('up',[0,1,0]));camera.focalLength=pose['focal'];camera.frameHeight=24.
    camera.animated=False
    p=g.getPass('GI')
    p.set_properties({'lumenScreenProbeAO':False,'kajiyaRTDGIAO':False,
        'gatherRayStats':False,'gatherLightingMode':'CommonCache','updateEnabled':True})
    checkpoint('cache-training')
    for _ in range(int(os.environ.get('AO_VISUAL_CACHE_FRAMES','4096'))):renderFrame()
    p.set_properties({'updateEnabled':False})
    frozen_updates=int(p.stats['worldCacheUpdates'])
    np.savez_compressed(OUT/'geometry.npz',position=read_output('Visibility.posW'),normal=read_output('Visibility.normW'))
    for mode,key,prefix in [('LumenScreenProbeGather','lumenScreenProbeAO','lumen'),
                            ('KajiyaRTDGI','kajiyaRTDGIAO','rtdgi')]:
        if sweep and prefix!='rtdgi': continue
        variants=[(False,'Kajiya','-off'),(True,'Kajiya','-on')]
        if prefix=='rtdgi' and (sweep or os.environ.get('AO_VISUAL_METHODS')=='1'):
            variants.append((True,'Lumen','-lumen'))
        cases=[(enabled,method,suffix,reuse) for reuse in ((False,True) if sweep else (True,))
               for enabled,method,suffix in variants]
        for enabled,method,suffix,reuse in cases:
            tag=prefix+suffix
            if sweep:
                p.set_properties({'kajiyaRTDGITemporalPermutations':reuse})
                tag=('reuse-' if reuse else 'center-')+tag
            if prefix=='rtdgi':
                p.set_properties({'kajiyaRTDGIAOMethod':method})
            p.set_properties({'finalGatherMode':mode})
            # Reset only the screen gather, preserving the frozen shared cache.
            p.set_properties({key:not enabled});p.set_properties({key:enabled})
            checkpoint(tag+'-settling')
            for _ in range(512):renderFrame()
            color=indirect=ao=None
            checkpoint(tag+'-capturing')
            for _ in range(32):
                renderFrame()
                c=read_output('GI.color')[...,:3];i=read_output('GI.indirect')[...,:3]
                color=c.astype(np.float64) if color is None else color+c
                indirect=i.astype(np.float64) if indirect is None else indirect+i
                if enabled:
                    texture=p.get_gather_diagnostic_texture('krtAO' if prefix=='rtdgi' else 'lspAO')
                    raw=np.asarray(texture.to_numpy()).copy()
                    a=raw.reshape(720,1280).astype(np.float32)/255. if prefix=='rtdgi' else raw[...,3].astype(np.float32)
                    ao=a.astype(np.float64) if ao is None else ao+a
            values={'color':(color/32).astype(np.float32),'indirect':(indirect/32).astype(np.float32)}
            if prefix=='rtdgi' and (sweep or os.environ.get('AO_VISUAL_METHODS')=='1'):
                values['preComposite']=np.asarray(p.get_gather_diagnostic_texture('krtSpatialFiltered').to_numpy()).copy()
            if enabled:values['ao']=(ao/32).astype(np.float32)
            assert all(np.isfinite(value).all() for value in values.values()),tag
            assert int(p.stats['worldCacheUpdates'])==frozen_updates,'Shared cache changed during comparison'
            if sweep:
                assert p.properties['kajiyaRTDGITemporalPermutations']==reuse
                assert p.stats['kajiyaRTDGIFrame']==544
                np.savez(OUT/(tag+'.npz'),**values)
            else:
                np.savez_compressed(OUT/(tag+'.npz'),**values)
            record={'tag':tag,'mode':mode,'ao':enabled,'stats':dict(p.stats),'properties':dict(p.properties)}
            records.append(record);checkpoint(tag+'-saved')
    manifest={'job':JOB,'camera':{'position':vector(camera.position),'target':vector(camera.target),
              'up':vector(camera.up),'focal':float(camera.focalLength),'frameHeight':float(camera.frameHeight)},
              'resolution':[1280,720],'frozenCacheUpdates':frozen_updates,'averagedFrames':32,
              'backend':'LumenWorldCache','hitLighting':'CommonCache','newPTSeconds':0,'records':records}
    (OUT/'complete.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
