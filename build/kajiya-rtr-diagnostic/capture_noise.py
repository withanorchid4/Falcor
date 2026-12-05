from falcor import *
from pathlib import Path
import os,runpy,json,traceback,sys,time
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=R/'build/kajiya-rtr-diagnostic'
OUT=Path(os.environ['RTR_NOISE_OUT']);OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(R/'build/kajiya-fg-quality-20261205/python-numpy'));import numpy as np
start=time.monotonic()
try:
    factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'))['render_graph_KajiyaRTDGI']
    g=factory(backend='kajiya',pass_name='WorldCache');p=g.getPass('WorldCache')
    linear=os.environ.get('RTR_LINEAR_SH','1')=='1';p.set_properties({'kajiyaLinearSH':linear})
    channels=['color','gatherSpecular','gatherDiffuse','indirect','unfilteredColor']
    if os.environ.get('RTR_RAW_CHECK','0')=='1':
        for c in ['specularRadianceHitDist','specularReflectance','diffuseRadianceHitDist','diffuseReflectance']:g.markOutput('WorldCache.'+c)
    if os.environ.get('RTR_RESOLVE_TAPS','0')=='1':
        for c in ['restirDebug','diffuseReflectance']:g.markOutput('WorldCache.'+c)
    for c in channels:g.markOutput('WorldCache.'+c)
    g.markOutput('Visibility.posW');g.addPass(createPass('ToneMapper',{'autoExposure':False}),'Display');g.addEdge('WorldCache.color','Display.src');g.markOutput('Display.dst')
    m.addGraph(g);m.setActiveGraph(g);m.resizeFrameBuffer(1280,720);m.loadScene(str(R/'scripts/scenes/Sponza.pyscene'));m.scene.animated=False;m.clock.pause()
    for light in m.scene.lights:
        light.active=light.name=='Atrium Sun'
        if light.name=='Atrium Sun':light.intensity=float3(50.)
    warm=int(os.environ.get('RTR_WARMUP','512'));samples=int(os.environ.get('RTR_SAMPLES','32'))
    for _ in range(warm):renderFrame()
    prep=time.monotonic()-start;w=np.array([.2126,.7152,.0722],np.float32)
    pos=g.getOutput('Visibility.posW').to_numpy()[...,:3];mask=np.isfinite(pos).all(-1)&(np.linalg.norm(pos,axis=-1)>0)
    mean={};mean_l={};m2={};first={};last={};peaks=[];peak_value=-1.
    raw_errors=0;raw_records=[];rejected_directions=0;rejected_pixel_frames=0
    for i in range(samples):
        renderFrame()
        if os.environ.get('RTR_RAW_CHECK','0')=='1':
            raw=g.getOutput('WorldCache.specularRadianceHitDist').to_numpy()
            invalid=(raw[...,3]!=0)&mask;count=int(np.count_nonzero(invalid));raw_errors+=count
            if os.environ.get('RTR_RESOLVE_TAPS','0')!='1':
                rejects=g.getOutput('WorldCache.diffuseReflectance').to_numpy()[...,3][mask]
                assert np.isfinite(rejects).all() and np.min(rejects)>=0
                rejected_directions+=int(rejects.sum());rejected_pixel_frames+=int(np.count_nonzero(rejects))
            if count:
                ys,xs=np.where(invalid);raw_records.append({'frame':i,'count':count,'xy':np.stack([xs,ys],-1).tolist(),'flags':raw[...,3][invalid].tolist()})
                taps={}
                if os.environ.get('RTR_RESOLVE_TAPS','0')=='1':
                    taps={'accumulator':g.getOutput('WorldCache.restirDebug').to_numpy(),'lut':g.getOutput('WorldCache.diffuseReflectance').to_numpy()}
                np.savez_compressed(OUT/('raw-error-'+str(i)+'.npz'),raw=raw,resolved=g.getOutput('WorldCache.specularReflectance').to_numpy(),display=g.getOutput('WorldCache.diffuseRadianceHitDist').to_numpy(),color=g.getOutput('WorldCache.color').to_numpy(),**taps)
        for c in channels:
            a=g.getOutput('WorldCache.'+c).to_numpy()[...,:3].copy();assert np.isfinite(a).all(),(c,i)
            l=a@w
            if i==0:mean[c]=a;mean_l[c]=l;m2[c]=np.zeros_like(l);first[c]=a.copy()
            else:
                mean[c]+=(a-mean[c])/(i+1);d=l-mean_l[c];mean_l[c]+=d/(i+1);m2[c]+=d*(l-mean_l[c])
            last[c]=a
            if c=='gatherSpecular':
                location=np.unravel_index(np.argmax(l),l.shape);peak=float(l[location]);peaks.append({'frame':i,'xy':[int(location[1]),int(location[0])],'luminance':peak})
                if peak>peak_value:
                    peak_value=peak;peak_specular=a.copy();peak_color=g.getOutput('WorldCache.color').to_numpy()[...,:3].copy()
    stats={};saved={'position':pos,'geometryMask':mask}
    for c in channels:
        std=np.sqrt(np.maximum(m2[c]/max(1,samples-1),0));mu=mean_l[c]
        stats[c]={'meanLuminance':float(mu[mask].mean()),'temporalRMS':float(np.sqrt(np.mean(std[mask]**2))),'meanTemporalStd':float(std[mask].mean()),'normalizedTemporalRMS':float(np.sqrt(np.mean(std[mask]**2))/max(mu[mask].mean(),1e-8))}
        saved[c+'_mean']=mean[c];saved[c+'_std']=std;saved[c+'_first']=first[c];saved[c+'_last']=last[c]
    saved['peak_specular']=peak_specular;saved['peak_color']=peak_color
    np.savez_compressed(OUT/'frames.npz',**saved)
    result={'resolution':[1280,720],'warmupFrames':warm,'samples':samples,'linearSH':linear,'projectionJitter':False,'externalTAA':False,'motionBlur':False,'seed':'native frame-index hash and native spp64 Sobol tables','preparationAndWarmupSeconds':prep,'measurementSeconds':time.monotonic()-start-prep,'PTSeconds':0,'rawNonfinitePixelFrames':raw_errors,'stats':stats,'passStats':dict(p.stats)}
    result['specularFramePeaks']=peaks;result['rawNonfiniteRecords']=raw_records
    result['reuseDiffuse']=dict(p.stats)['kajiyaRTRReuseDiffuse']
    result['rejectedDegenerateDirections']=rejected_directions;result['rejectedDirectionPixelFrames']=rejected_pixel_frames
    (OUT/'complete.json').write_text(json.dumps(result,indent=2));print('NOISE_CAPTURE_COMPLETE',json.dumps(stats),flush=True)
    assert raw_errors==0,raw_errors
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
