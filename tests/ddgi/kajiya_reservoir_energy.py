"""Read back each reservoir and replay its local estimate separately from Resolve.

Uses existing SponzaLambert PT references; never renders PT.
"""
from pathlib import Path
import os,sys,json,runpy,traceback,time
if os.environ.get('FG_PT_PYTHON_PATH'):sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *
ROOT=Path(__file__).resolve().parents[2];REF=ROOT/'build/worldcache-fg-pt-brightness-01'
OUT=Path(os.environ['FG_PT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
Y=np.array([.2126,.7152,.0722]);records=[]
class NoRegister:
    def addGraph(self,g):pass
def half(word,high=False):
    return ((word>>16) if high else (word&65535)).astype(np.uint16).view(np.float16).astype(np.float64)
def normal(word):
    n=np.stack((word&2047,(word>>11)&1023,word>>21),axis=-1)/np.array([2047,1023,2047])*2-1
    return n/np.maximum(np.linalg.norm(n,axis=-1,keepdims=True),1e-20)
def smooth(a,b,x):
    t=np.clip((x-a)/(b-a),0,1);return t*t*(3-2*t)
try:
    m.resizeFrameBuffer(640,360);m.profiler.enabled=False
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    configure=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='helper')['configure_scene']
    views=json.loads((REF/'complete.json').read_text())['views']
    selected=os.environ.get('FG_STAGE_VIEWS','indirect-wall,atrium').split(',')
    samples=int(os.environ.get('FG_STAGE_SAMPLES','96'));warmup=int(os.environ.get('FG_STAGE_WARMUP','4096'))
    for view in reversed(views):
        if view['name'] not in selected:continue
        mask=np.load(REF/('comparison-'+view['name']+'.npz'))['mask']
        g=factory(backend='wc',comparison_mode='KajiyaRTDGI');g.updatePass('Visibility',{'adjustShadingNormals':True})
        p=g.getPass('GI');p.set_properties({'kajiyaRTDGIAO':False,'lumenScreenProbeAO':False})
        if os.environ.get('FG_STAGE_PROPERTIES'):p.set_properties(json.loads(os.environ['FG_STAGE_PROPERTIES']))
        for ch in ('GI.indirect','GI.restirDebug','Visibility.posW'):g.markOutput(ch)
        m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
        configure(m,{'sun_override':'Atrium Sun'});c=m.scene.camera
        c.position=float3(*view['position']);c.target=float3(*view['target']);c.up=float3(0,1,0)
        c.focalLength=view['focal'];c.frameHeight=24.;c.animated=False
        for _ in range(warmup):renderFrame()
        frozen=os.environ.get('FG_FREEZE_CACHE')=='1'
        if frozen:
            p.set_properties({'updateEnabled':False})
            for _ in range(1024):renderFrame()
        firstFrame=int(p.stats['kajiyaRTDGIFrame'])
        def tex(name):return np.asarray(p.get_gather_diagnostic_texture(name).to_numpy()).copy()
        frames=[];sums={};squares={};previous={};diffSquares={}
        for index in range(samples):
            renderFrame();frame=firstFrame+index;phase=((1,1),(1,0),(0,0),(0,1))[frame&3]
            yy=slice(phase[1],None,2);xx=slice(phase[0],None,2);hm=mask[yy,xx]
            pos=np.asarray(g.get_output('Visibility.posW').to_numpy())[...,:3].copy().astype(np.float64)
            packed=tex('krtPackedNormal').view(np.uint32);word=packed[...,0]
            albedo=(np.stack([(word>>s)&255 for s in (0,8,16)],axis=-1).astype(float)/255)**2
            n=normal(packed[...,1])[yy,xx];receiver=pos[yy,xx]
            depth=1/np.maximum(tex('krtFullDepth')[yy,xx].astype(float).reshape(hm.shape),1e-20)
            nearEnd=depth*(80/360*.5)
            temporalPacked=tex('krtPackedTemporal');radiance=tex('krtTemporalRadiance')[...,:3].astype(float)
            row={'frame':frame,'validation':frame%3==0}
            for name in ('krtTemporalReservoir','krtSpatialReservoir0','krtSpatialReservoir1'):
                raw=tex(name);sx=raw[...,0]&65535;sy=raw[...,0]>>16
                valid=(raw[...,0]!=0)&(sx<320)&(sy<180)
                sx=np.minimum(sx,319);sy=np.minimum(sy,179)
                source=temporalPacked[sy,sx]
                offset=np.stack((half(source[...,1]),half(source[...,1],True),half(source[...,2])),axis=-1)
                endpoint=pos[phase[1]+sy*2,phase[0]+sx*2]+offset
                segment=endpoint-receiver;distance=np.linalg.norm(segment,axis=-1)
                cosine=np.maximum(0,np.sum(n*segment/np.maximum(distance[...,None],1e-20),axis=-1))
                weight=half(raw[...,1],True);M=half(raw[...,1]);value=radiance[sy,sx]*weight[...,None]*(2*cosine[...,None])*albedo[yy,xx]
                value=np.where(valid[...,None],value,0)
                far=value*smooth(nearEnd*.5,nearEnd,distance)[...,None]
                assert np.isfinite(value).all(),name
                row[name]=float((value@Y)[hm].mean());row[name+'Far']=float((far@Y)[hm].mean())
                row[name+'Empty']=float(np.mean(~valid[hm]));row[name+'WAtCap']=float(np.mean(weight[hm]>=9.99));row[name+'M']=float(M[hm].mean())
            debug=np.asarray(g.get_output('GI.restirDebug').to_numpy()).copy().astype(float)
            row['resolveNear']=float(debug[...,0][mask].mean());row['resolveFar']=float(debug[...,1][mask].mean())
            row['resolveNearZeroDenominator']=float(np.mean(debug[...,2][mask]<1e-10));row['resolveFarZeroDenominator']=float(np.mean(debug[...,3][mask]<1e-10))
            for name in ('krtResolved','krtTemporalFiltered','krtSpatialFiltered'):
                value=tex(name)[...,:3].astype(float)*albedo
                row[name]=float((value@Y)[mask].mean());sums[name]=sums.get(name,0)+value;squares[name]=squares.get(name,0)+value*value
                if name in previous:diffSquares[name]=diffSquares.get(name,0)+(value-previous[name])**2
                previous[name]=value
            assert abs(row['resolveNear']+row['resolveFar']-row['krtResolved'])<1e-4
            candidate=tex('krtCandidateRadiance')[...,:3].astype(float);pdf=tex('krtCandidateHit')[...,3].astype(float)
            value=np.divide(candidate*albedo[yy,xx],abs(pdf[...,None])*np.pi,out=np.zeros_like(candidate),where=(abs(pdf[...,None])>0)&np.isfinite(pdf[...,None]))
            if frame%3!=0:row['candidateFullTraceMean']=float((value@Y)[hm].mean())
            frames.append(row)
        means={key:float(np.mean([f[key] for f in frames if key in f])) for key in set().union(*(f.keys() for f in frames))}
        noise={name:float(np.sqrt((diffSquares[name]/(samples-1))[mask].mean())) for name in diffSquares}
        np.savez_compressed(OUT/(view['name']+'.npz'),**{name:value/samples for name,value in sums.items()},
            **{name+'Variance':np.maximum(squares[name]/samples-(sums[name]/samples)**2,0) for name in sums})
        record={'view':view['name'],'AO':bool(p.properties['kajiyaRTDGIAO']),'cacheFrozen':frozen,'warmupFrames':warmup,'sampleFrames':samples,'means':means,'frameMeans':frames,'rgbTemporalDifferenceRMS':noise,'stats':dict(p.stats),'properties':dict(p.properties)}
        records.append(record);(OUT/'progress.json').write_text(json.dumps(records,indent=2));m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
