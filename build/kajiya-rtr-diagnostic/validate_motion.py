from falcor import *
from pathlib import Path
import os,runpy,json,traceback,sys,time
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=R/'build/kajiya-rtr-diagnostic'
OUT=O/'validation-final-motion-corrected';OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(R/'build/kajiya-fg-quality-20261205/python-numpy'));import numpy as np
try:
    factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'))['render_graph_KajiyaRTDGI']
    g=factory(backend='kajiya',pass_name='WorldCache');p=g.getPass('WorldCache');p.set_properties({'kajiyaLinearSH':False})
    for c in ['color','gatherSpecular','gatherDiffuse','indirect','unfilteredColor','specularRadianceHitDist']:g.markOutput('WorldCache.'+c)
    m.addGraph(g);m.setActiveGraph(g);m.resizeFrameBuffer(1280,720);m.loadScene(str(R/'scripts/scenes/Sponza.pyscene'));m.clock.pause();m.scene.animated=False
    for light in m.scene.lights:
        light.active=light.name=='Atrium Sun'
        if light.name=='Atrium Sun':light.intensity=float3(50.)
    camera=m.scene.camera
    initial=tuple(float(v) for v in [camera.position.x,camera.position.y,camera.position.z])
    target=tuple(float(v) for v in [camera.target.x,camera.target.y,camera.target.z])
    for _ in range(512):renderFrame()
    saved={};checks=[];snapshots={0,15,31,47,63,79,95,111,127,143,159,191,223}
    for i in range(224):
        # Round trip translates position and target together; no animated scene.
        offset=1.25*np.sin(np.pi*min(i,127)/127.) if i<128 else 0.
        expectedPosition=[initial[0]+float(offset),initial[1],initial[2]];expectedTarget=[target[0]+float(offset),target[1],target[2]]
        camera.position=float3(*expectedPosition);camera.target=float3(*expectedTarget)
        renderFrame()
        color=g.getOutput('WorldCache.color').to_numpy();raw=g.getOutput('WorldCache.specularRadianceHitDist').to_numpy()
        assert np.isfinite(color).all() and np.isfinite(raw).all() and float(color[...,:3].mean())>1e-4,i
        actualPosition=[float(camera.position.x),float(camera.position.y),float(camera.position.z)]
        actualTarget=[float(camera.target.x),float(camera.target.y),float(camera.target.z)]
        assert np.max(np.abs(np.array(actualPosition)-expectedPosition))<1e-5
        assert np.max(np.abs(np.array(actualTarget)-expectedTarget))<1e-5
        assert np.count_nonzero(raw[...,3])==0,(i,'nonfinite stage flags')
        spec=g.getOutput('WorldCache.gatherSpecular').to_numpy()[...,:3]
        checks.append({'frame':i,'offsetMeters':float(offset),'actualPosition':actualPosition,'actualTarget':actualTarget,'meanColor':float(color[...,:3].mean()),'maxSpecular':float(spec.max()),'rawNonfinitePixels':0})
        if i in snapshots:saved['color_'+str(i)]=color[...,:3];saved['specular_'+str(i)]=spec
    # Same-scene material change triggers material data refresh without replacing Scene.
    material=m.scene.materials[0];original=material.roughness;material.roughness=.8
    for _ in range(8):renderFrame()
    material.roughness=original
    for _ in range(8):renderFrame()
    # Disable/re-enable GI exercises history invalidation after an execution gap.
    p.set_properties({'enableGI':False});renderFrame();p.set_properties({'enableGI':True})
    for _ in range(16):renderFrame()
    final=g.getOutput('WorldCache.color').to_numpy();assert np.isfinite(final).all()
    p.set_properties({'kajiya':False,'worldCache':False,'enableGI':False})
    for _ in range(4):renderFrame()
    assert not dict(p.stats)['kajiyaRTRActive']
    assert np.isfinite(g.getOutput('WorldCache.color').to_numpy()).all()
    p.set_properties({'kajiya':True,'worldCache':True,'enableGI':True})
    for _ in range(16):renderFrame()
    assert dict(p.stats)['kajiyaRTRActive']
    assert np.isfinite(g.getOutput('WorldCache.color').to_numpy()).all()
    np.savez_compressed(OUT/'frames.npz',**saved)
    (OUT/'complete.json').write_text(json.dumps({'resolution':[1280,720],'linearSH':False,'cameraPath':'128 frame X-axis forward/back 1.25m sinusoidal roundtrip +96 frame stationary','TAA':False,'motionBlur':False,'PTSeconds':0,'checks':checks,'finalStats':dict(p.stats),'materialRefresh':True,'giToggle':True,'backendRoundTripSameScene':True},indent=2))
    print('RTR_MOTION_VALIDATION_PASS',flush=True)
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
