"""Mogwai integration check: upstream GBuffer results and camera remain unchanged.

Also captures full-frame profiler data without synchronous per-dispatch timing.
"""
import hashlib,json,time,uuid,os
from pathlib import Path
from falcor import RenderGraph,createPass

ROOT=Path(__file__).resolve().parents[2];native=os.environ.get('NATIVE_ISOLATION')=='1';out=ROOT/('build/falcor-traversal/native-integration-isolation' if native else 'build/falcor-traversal/isolation');out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(1920,1080);m.clock.pause();m.ui=False
m.loadScene(str(ROOT/'scripts/scenes/Sponza.pyscene'))
graph=RenderGraph('TraversalIsolation')
graph.addPass(createPass('GBufferRT',{'samplePattern':'Center','useDOF':False}),'Original')
graph.markOutput('Original.posW');graph.markOutput('Original.normW')
m.addGraph(graph)
m.profiler.enabled=True
def camera_state():
    c=m.scene.camera;return [[c.position.x,c.position.y,c.position.z],[c.target.x,c.target.y,c.target.z],[c.up.x,c.up.y,c.up.z],c.focalLength,c.frameHeight,c.aspectRatio]
capture_index=0
def texture_hashes(names):
    global capture_index
    folder=out/f'capture-{capture_index}-{uuid.uuid4().hex[:8]}';folder.mkdir(exist_ok=True);capture_index+=1
    m.frameCapture.outputDir=str(folder);m.frameCapture.baseFilename='isolation';m.frameCapture.captureAllOutputs=False
    m.frameCapture.capture()
    hashes={}
    for name in names:
        previous=None;stable=0
        for attempt in range(200):
            files=list(folder.glob('*'+name+'*'))
            signature=(files[0].stat().st_size,files[0].stat().st_mtime_ns) if files else (0,0)
            stable=stable+1 if signature==previous and signature[0]>0 else 0
            if stable>=10:
                hashes[name]=hashlib.sha256(files[0].read_bytes()).hexdigest();break
            previous=signature;time.sleep(.1)
        else:raise AssertionError('Frame capture did not finish: '+name)
    return hashes
def snapshot():
    return texture_hashes(('Original.posW','Original.normW'))
def capture():
    for _ in range(20):m.renderFrame()
    m.profiler.start_capture(128)
    for _ in range(100):m.renderFrame()
    return m.profiler.end_capture()
baseline_profile=capture();baseline=snapshot();camera=camera_state()
p=createPass('RayTraversalExperiment',{'cellSize':.4})
graph.addPass(p,'Experiment');graph.markOutput('Experiment.result');graph.markOutput('Experiment.color')
disabled_profile=capture();assert snapshot()==baseline and camera_state()==camera,(snapshot(),baseline,camera_state(),camera)
assert not p.enabled and not p.getStats()['hasOccupancy'] and p.getStats()['traceCount']==0
rows=[dict(state='without-pass',profile=baseline_profile),dict(state='disabled',profile=disabled_profile)]
p.enabled=True
for algorithm in (('amd-brixelizer-native',) if native else ('sdf','sdf-enhanced','dda','hdda','hdda-packed','fast-hdda','roma-snap','roma-nosnap','hwrt','brixelizer')):
    p.algorithm=algorithm;profile=capture()
    assert p.getStats()['status']=='Ready',p.getStats()
    assert snapshot()==baseline and camera_state()==camera,(snapshot(),baseline,camera_state(),camera)
    rows.append(dict(state=algorithm,profile=profile))
p.enabled=False;capture();assert snapshot()==baseline and not p.getStats()['hasOccupancy']
# Reset the stochastic renderer to frame zero for each comparison.
graph.addPass(createPass('MinimalPathTracer',{'maxBounces':1}),'OriginalPT')
graph.addEdge('Original.vbuffer','OriginalPT.vbuffer');graph.addEdge('Original.viewW','OriginalPT.viewW');graph.markOutput('OriginalPT.color')
m.renderFrame();off=texture_hashes(('OriginalPT.color',))['OriginalPT.color']
p.algorithm='amd-brixelizer-native' if native else 'brixelizer';p.enabled=True
for _ in range(20):m.renderFrame()
assert p.getStats()['status']=='Ready',p.getStats()
graph.updatePass('OriginalPT',{'maxBounces':1});m.renderFrame()
on=texture_hashes(('OriginalPT.color',))['OriginalPT.color']
assert on==off,'Experiment changed frame-zero path tracer color'
(out/'verification.json').write_text(json.dumps(dict(passed=True,upstream_hashes=baseline,camera=camera,rows=rows,path_tracer_color_hash_off=off,path_tracer_color_hash_on=on),indent=2,default=lambda x:x.tolist()))
print('TRAVERSAL_ISOLATION_PASS',flush=True)
exit()
