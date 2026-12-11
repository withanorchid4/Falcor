"""Three-view WC FG+AO brightness versus PT; entire PT phase <=300 wall seconds.

Required: FG_PT_OUTPUT=new absolute directory; FG_PT_PYTHON_PATH=cp310 numpy path.
No PT warmup/reference is rendered outside the single budgeted PT phase.
"""
from pathlib import Path
import os,sys,json,runpy,time,traceback,hashlib
if os.environ.get('FG_PT_PYTHON_PATH'):sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_PT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
LUMA=np.array([.2126,.7152,.0722])
VIEWS=[{'name':'atrium','position':[-9,1.6,0],'target':[8,2.5,0],'focal':18},
       {'name':'reverse','position':[8,1.6,0],'target':[-8,2.5,0],'focal':18},
       {'name':'indirect-wall','position':[-2,1.6,-3.8],'target':[0,1.6,-5.3],'focal':24}]
info={'views':VIEWS,'resolution':[640,360],'scene':'SponzaLambert','backend':'LumenWorldCache',
      'lighting':'CommonCache','aoBothEnabled':True,'sppPerFrame':8,'ptBudgetSeconds':300,
      'ptPhaseStopSeconds':285,'ptTargetPerSequenceSeconds':35,'ptSequencesPerView':2,
      'fgSampleFrames':32,'fgWarmupTargets':[512,1024,2048,4096],'fgRecords':[],
      'ptRecords':[],'notes':['No performance ranking. Both FG use own native internal filters.',
      'PT uses same center-sampled GBuffer and primary-normal correction; no DOF.',
      'PT phase includes graph setup, first shader/PT frame, samples, fences and saves.',
      'First shader/PT frame is kept in first reference and counted in the total budget.']}
class NoRegister:
    def addGraph(self,g):pass
def write(name='progress.json'):(OUT/name).write_text(json.dumps(info,indent=2),encoding='utf-8')
def camera(view):
    c=m.scene.camera;c.position=float3(*view['position']);c.target=float3(*view['target']);c.up=float3(0,1,0)
    c.focalLength=view['focal'];c.frameHeight=24.;c.animated=False
def array(g,ch):return np.asarray(g.get_output(ch).to_numpy())[...,:3].copy()
def sync(g,ch):g.get_output(ch).device.wait()
def capture(tag):
    m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
    m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
def summarize(color,indirect,mask):
    y=color@LUMA;i=indirect@LUMA;d=y-i
    return {'totalMean':float(y[mask].mean()),'indirectMean':float(i[mask].mean()),
            'shadowFraction':float(np.mean(d[mask]<1e-6))}

ptGraph=None;ptStart=None
try:
    m.resizeFrameBuffer(640,360);m.profiler.enabled=False
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    sceneHelper=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='fg_pt_helper')
    for view in VIEWS:
        for mode in ('KajiyaRTDGI','LumenScreenProbeGather'):
            g=factory(backend='wc',comparison_mode=mode,lighting_mode='CommonCache')
            g.updatePass('Visibility',{'adjustShadingNormals':True})
            for ch in ('GI.color','GI.indirect','Visibility.normW','Visibility.posW'):g.markOutput(ch)
            p=g.getPass('GI');p.set_properties({'lumenScreenProbeAO':True,'kajiyaRTDGIAO':True,'gatherRayStats':False})
            m.addGraph(g);m.setActiveGraph(g)
            start=time.perf_counter();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
            sceneHelper['configure_scene'](m,{'sun_override':'Atrium Sun'});camera(view)
            loadSeconds=time.perf_counter()-start
            rendered=0;checks=[];previous=None;converged=False
            warmStart=time.perf_counter()
            for target in info['fgWarmupTargets']:
                while rendered<target:renderFrame();rendered+=1
                totals=[];indirects=[]
                for _ in range(16):
                    renderFrame();rendered+=1
                    c=array(g,'GI.color');i=array(g,'GI.indirect')
                    mask=np.linalg.norm(array(g,'Visibility.normW'),axis=-1)>.5
                    totals.append(float((c@LUMA)[mask].mean()));indirects.append(float((i@LUMA)[mask].mean()))
                check={'frame':rendered,'totalMean':float(np.mean(totals)),'indirectMean':float(np.mean(indirects))}
                if previous is not None:
                    check['indirectRelativeChange']=abs(check['indirectMean']-previous['indirectMean'])/max(abs(previous['indirectMean']),1e-8)
                    converged=target>=1024 and check['indirectRelativeChange']<.01
                checks.append(check);previous=check
                if converged:break
            warmSeconds=time.perf_counter()-warmStart
            colorSum=None;indirectSum=None;colorSquare=None;indirectSquare=None;means=[]
            for _ in range(info['fgSampleFrames']):
                renderFrame();c=array(g,'GI.color').astype(np.float64);i=array(g,'GI.indirect').astype(np.float64)
                if colorSum is None:
                    colorSum=np.zeros_like(c);indirectSum=np.zeros_like(i)
                    colorSquare=np.zeros_like(c);indirectSquare=np.zeros_like(i)
                colorSum+=c;indirectSum+=i;colorSquare+=c*c;indirectSquare+=i*i
                means.append([float((c@LUMA)[mask].mean()),float((i@LUMA)[mask].mean())])
            n=info['fgSampleFrames'];meanColor=colorSum/n;meanIndirect=indirectSum/n
            normal=array(g,'Visibility.normW');position=array(g,'Visibility.posW')
            tag=view['name']+'-'+mode
            np.savez_compressed(OUT/(tag+'.npz'),color=meanColor.astype(np.float32),indirect=meanIndirect.astype(np.float32),
                colorVariance=np.maximum(colorSquare/n-meanColor*meanColor,0).astype(np.float32),
                indirectVariance=np.maximum(indirectSquare/n-meanIndirect*meanIndirect,0).astype(np.float32),
                normal=normal,position=position,frameMeans=np.asarray(means))
            capture(tag+'-last')
            stats=dict(p.stats)
            assert stats['gatherLightingMode']=='CommonCache' and stats['cacheResourceStats']['backend']=='WorldCache'
            assert stats['cacheResourceStats']['totalBytes']>0 and stats['lumenScreenProbeAO'] and stats['kajiyaRTDGIAO']
            info['fgRecords'].append({'view':view['name'],'mode':mode,'loadSeconds':loadSeconds,
                'warmupSeconds':warmSeconds,'warmupFrames':rendered,'warmupChecks':checks,'warmupConverged':converged,
                'sampleFrames':n,'properties':dict(p.properties),'stats':stats,
                'means':summarize(meanColor,meanIndirect,mask)})
            write();m.removeGraph(g);del p,g

    # One continuous, globally timed PT phase. No FG work is interleaved here.
    ptStart=time.perf_counter();ptStop=ptStart+info['ptPhaseStopSeconds']
    ptFactory=runpy.run_path(str(ROOT/'scripts/PTReference.py'),init_globals={'m':NoRegister()})['render_graph_PTReference']
    ptGraph=ptFactory();ptGraph.updatePass('Visibility',{'adjustShadingNormals':True})
    ptGraph.getPass('Accumulate').set_properties({'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
    ptGraph.unmarkOutput('Display.dst')
    for ch in ('Accumulate.output','Visibility.normW','Visibility.posW'):ptGraph.markOutput(ch)
    m.addGraph(ptGraph);m.setActiveGraph(ptGraph)
    pt=ptGraph.getPass('PT');pt.useFixedSeed=True;acc=ptGraph.getPass('Accumulate')
    info['ptProperties']=dict(pt.properties);info['ptPreparationFrames']=[]
    sequenceCount=len(VIEWS)*2;finished=0
    for vi,view in enumerate(VIEWS):
        camera(view)
        for sequence in range(2):
            acc.reset();base=410001+vi*100000+sequence*50000;frames=0;renderSeconds=0.;lastFrame=.1
            # Only the very first frame may compile. Count it in sequence A and
            # inside the global budget, then allocate formal sampling dynamically.
            if finished==0:
                t=time.perf_counter();pt.fixedSeed=base;renderFrame();sync(ptGraph,'Accumulate.output')
                dt=time.perf_counter()-t;frames=1;renderSeconds+=dt
                info['ptPreparationFrames'].append({'seconds':dt,'spp':8,'includedInFirstSequence':True})
            remaining=sequenceCount-finished
            allowance=max(0.,min(info['ptTargetPerSequenceSeconds'],(ptStop-time.perf_counter()-15.)/remaining))
            sampleStart=time.perf_counter();formalSeconds=0.
            while formalSeconds<allowance and time.perf_counter()+max(.2,lastFrame*2)<ptStop-12.:
                pt.fixedSeed=base+frames;t=time.perf_counter();renderFrame();sync(ptGraph,'Accumulate.output')
                lastFrame=time.perf_counter()-t;renderSeconds+=lastFrame;frames+=1
                formalSeconds=time.perf_counter()-sampleStart
            if not frames:raise RuntimeError('PT total budget exhausted before all references; no extension allowed')
            tag='pt-'+view['name']+'-'+('a' if sequence==0 else 'b')
            t=time.perf_counter();capture(tag);sync(ptGraph,'Accumulate.output')
            # Native EXR writers are async; wait for the three files to stabilize
            # without rendering another PT frame, inside the same global budget.
            previous=None;stableSince=None
            while True:
                paths=list(OUT.glob(tag+'.*.exr'))
                signature=[(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in paths]
                now=time.perf_counter()
                if len(paths)==3 and all(p.stat().st_size>8 for p in paths) and signature==previous:
                    if stableSince is not None and now-stableSince>=.3:break
                    if stableSince is None:stableSince=now
                else:stableSince=None
                previous=signature
                if now>=ptStop:raise RuntimeError('PT save exceeded conservative deadline')
                time.sleep(.03)
            saveSeconds=time.perf_counter()-t
            info['ptRecords'].append({'view':view['name'],'sequence':sequence,'tag':tag,'frames':frames,'spp':frames*8,
                'seedStart':base,'seedEnd':base+frames-1,'renderSeconds':renderSeconds,
                'formalSamplingSeconds':formalSeconds,'formalAllowanceSeconds':allowance,'saveSeconds':saveSeconds})
            finished+=1;info['ptPhaseElapsedSeconds']=time.perf_counter()-ptStart;write()
    sync(ptGraph,'Accumulate.output');m.removeGraph(ptGraph);ptGraph=None
    info['ptPhaseElapsedSeconds']=time.perf_counter()-ptStart
    assert info['ptPhaseElapsedSeconds']<=300,info['ptPhaseElapsedSeconds']
    info['ptWithin300Seconds']=True;info['complete']=True;write('complete.json')
except BaseException:
    if ptStart is not None:info['ptPhaseElapsedSeconds']=time.perf_counter()-ptStart
    if ptGraph is not None:m.removeGraph(ptGraph)
    write();(OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
