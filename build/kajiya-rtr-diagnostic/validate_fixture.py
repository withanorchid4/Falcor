from falcor import *
from pathlib import Path
import os,runpy,json,traceback,sys
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=R/'build/kajiya-rtr-diagnostic';OUT=Path(os.environ['RTR_VALIDATION_OUT']);OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(R/'build/kajiya-fg-quality-20261205/python-numpy'));import numpy as np
try:
    factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'))['render_graph_KajiyaRTDGI']
    g=factory(backend='kajiya',pass_name='WorldCache');p=g.getPass('WorldCache');p.set_properties({'kajiyaLinearSH':False})
    for c in ['gatherSpecular','specularRadianceHitDist','unfilteredColor']:g.markOutput('WorldCache.'+c)
    g.markOutput('Visibility.posW');m.addGraph(g);m.setActiveGraph(g);m.resizeFrameBuffer(640,360);m.loadScene(str(O/'reflection_fixture.pyscene'));m.clock.pause();m.scene.animated=False
    nee=os.environ.get('RTR_FIXTURE_NEE','0')=='1';perfect=os.environ.get('RTR_FIXTURE_PERFECT','0')=='1'
    if perfect:m.scene.getMaterial('MirrorFloor').roughness=0.
    if 'RTR_FIXTURE_ROUGHNESS' in os.environ:m.scene.getMaterial('MirrorFloor').roughness=float(os.environ['RTR_FIXTURE_ROUGHNESS'])
    diffuse=os.environ.get('RTR_FIXTURE_DIFFUSE','0')=='1'
    if diffuse:
        floor=m.scene.getMaterial('MirrorFloor');floor.metallic=0.;floor.roughness=1.;floor.baseColor=float4(.8,.8,.8,1.)
        for light in m.scene.lights:light.active=False
    settings=m.scene.renderSettings;settings.useEmissiveLights=nee;settings.useEnvLight=False;m.scene.renderSettings=settings
    results={'emissiveNEE':nee,'perfectMirror':perfect,'diffuseFloor':diffuse,'roughness':float(m.scene.getMaterial('MirrorFloor').roughness),'framesPerColor':192,'PTSeconds':0}
    for tag,color in [('red',float3(4.,.01,.01)),('blue',float3(.01,.01,4.))]:
        m.scene.getMaterial('ReflectionTarget').emissiveColor=color
        for _ in range(192):renderFrame()
        spec=g.getOutput('WorldCache.gatherSpecular').to_numpy();pos=g.getOutput('Visibility.posW').to_numpy();raw=g.getOutput('WorldCache.specularRadianceHitDist').to_numpy()
        mask=(np.abs(pos[...,1])<.005)&(np.abs(pos[...,0])<2.8)&(pos[...,2]>-1)&(pos[...,2]<3.5)
        rgb=spec[...,:3][mask].mean(0)
        direct=g.getOutput('WorldCache.unfilteredColor').to_numpy()[...,:3][mask].mean(0)
        assert np.isfinite(spec).all() and np.isfinite(raw).all()
        errors=int(np.count_nonzero(raw[...,3][mask]));results[tag]={'floorPixels':int(mask.sum()),'reflectionMeanRGB':rgb.tolist(),'directMeanRGB':direct.tolist(),'rawNonfinitePixels':errors}
        np.savez_compressed(OUT/(tag+'.npz'),specular=spec,color=g.getOutput('WorldCache.color').to_numpy(),position=pos,raw=raw)
        assert errors==0,results[tag]
        checked=direct if diffuse else rgb
        assert checked[0 if tag=='red' else 2]>.001 and checked[0 if tag=='red' else 2]>checked[2 if tag=='red' else 0]*3,results[tag]
    (OUT/'complete.json').write_text(json.dumps(results,indent=2));print('FIXTURE_PASS',results,flush=True)
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
