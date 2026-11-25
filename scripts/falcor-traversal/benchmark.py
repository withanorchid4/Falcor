"""Run inside Mogwai. Native camera-ray regression and GPU timing suite.

Configuration JSON path: TRAVERSAL_EXPERIMENT_CONFIG. All files go under build/.
Shader timing includes camera generation. Raw .bin = tightly packed float32 HxWx4.
"""
import json
import os
from pathlib import Path
import random
import time
from falcor import RenderGraph, createPass, float3

ROOT=Path(__file__).resolve().parents[2]
config_path=os.environ.get('TRAVERSAL_EXPERIMENT_CONFIG')
config=json.loads(Path(config_path).read_text(encoding='utf-8')) if config_path else {}
out=Path(config.get('output',ROOT/'build/falcor-traversal/benchmark'))
out.mkdir(parents=True,exist_ok=True)
width,height=config.get('resolution',[1920,1080]);warmup=config.get('warmup',20);frames=config.get('frames',100)
cells=config.get('cells',[.4]);scenes=config.get('scenes',['sponza'])
algorithms=[('sdf','sdf',1),('sdf-1.1','sdf-enhanced',1.1),('sdf-1.2','sdf-enhanced',1.2),
    ('sdf-1.4','sdf-enhanced',1.4),('sdf-1.6','sdf-enhanced',1.6),('dda','dda',1),
    ('hdda','hdda',1),('hdda-packed','hdda-packed',1),('fast-hdda','fast-hdda',1),
    ('roma-snap','roma-snap',1),('roma-nosnap','roma-nosnap',1),('hwrt','hwrt',1),
    ('brixelizer','brixelizer',1),('brixelizer-dense','brixelizer-dense',1),('brixelizer-atlas-8','brixelizer-atlas-8',1)]
if config.get('onlyAlgorithms'):algorithms=[a for a in algorithms if a[0] in config['onlyAlgorithms']]
suite=[]
def render_ready(p):
    for attempt in range(16):
        m.renderFrame();stats=p.getStats()
        if stats['status']=='Ready':return stats
        assert p.enabled,stats
    raise AssertionError('Experiment did not finish retiring resources: '+str(stats))
m.resizeFrameBuffer(width,height)
m.clock.pause()
for scene in scenes:
    path=ROOT/'scripts/scenes'/('Sponza.pyscene' if scene=='sponza' else 'EmeraldSquare.pyscene')
    m.loadScene(str(path))
    old=ROOT/'build/roma-comparison'/scene/'cell-0.2/comparison.json'
    camera=json.loads(old.read_text())['camera']
    cam=m.scene.camera;cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up'])
    cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight']
    for cell in cells:
        folder=out/scene/f'cell-{cell:g}';folder.mkdir(parents=True,exist_ok=True)
        graph=RenderGraph('TraversalBenchmark')
        p=createPass('RayTraversalExperiment',{'cellSize':cell,'synchronousTiming':True})
        graph.addPass(p,'Experiment');graph.markOutput('Experiment.color');graph.markOutput('Experiment.result');m.addGraph(graph)
        m.renderFrame();disabled=p.getStats()
        assert not p.enabled and disabled['buildCount']==0 and disabled['traceCount']==0 and not disabled['hasOccupancy']
        p.enabled=True
        generation=[]
        for iteration in range(config.get('buildWarmup',0)+config.get('buildFrames',1)):
            p.rebuild();record={};build_start=time.perf_counter()
            for algorithm in ('sdf','hdda','hdda-packed','roma-snap','brixelizer'):
                p.algorithm=algorithm;stats=render_ready(p)
                if algorithm=='sdf':record.update(voxelizationMs=stats['voxelizationMs'],jfaAndEncodingMs=stats['jfaAndEncodingMs'])
                else:record[algorithm+'BuildMs']=stats['structureMs']
            record['hostBuildWallMs']=(time.perf_counter()-build_start)*1000
            print('TRAVERSAL_BUILD_PASS',scene,cell,iteration,flush=True)
            if iteration>=config.get('buildWarmup',0):generation.append(record)
        if config.get('generationOnly',False):
            case=dict(scene=scene,cell=cell,resolution=[width,height],generation=generation,grid=p.getStats())
            (folder/'timings.json').write_text(json.dumps(case,indent=2),encoding='utf-8')
            p.enabled=False;m.removeGraph(graph);continue
        samples={name:[] for name,_,_ in algorithms};rng=random.Random(2014)
        for iteration in range(warmup+frames):
            order=algorithms.copy();rng.shuffle(order)
            for name,algorithm,omega in order:
                p.algorithm=algorithm;p.setOmega(omega)
                start=time.perf_counter();m.renderFrame();wall=(time.perf_counter()-start)*1000
                stats=p.getStats();assert stats['status']=='Ready',stats
                if iteration>=warmup:samples[name].append(dict(traceMs=stats['traceMs'],visualizeMs=stats['visualizeMs'],steadyPassMs=stats['steadyPassMs'],hostFrameWallMs=wall))
        for name,algorithm,omega in algorithms:
            p.algorithm=algorithm;p.setOmega(omega);m.renderFrame();p.saveResults(str(folder/(name+'.bin')))
        for manual in ('brixelizer-dense-manual','brixelizer-atlas-manual'):
            p.algorithm=manual;render_ready(p);p.saveResults(str(folder/(manual+'.bin')))
        p.algorithm='dda-absolute';render_ready(p);p.saveResults(str(folder/'dda-absolute.bin'))
        case=dict(scene=scene,cell=cell,resolution=[width,height],camera=camera,warmup=warmup,frames=frames,
            buildWarmup=config.get('buildWarmup',0),buildFrames=config.get('buildFrames',1),generation=generation,
            samples=samples,grid=p.getStats(),disabled=disabled)
        (folder/'timings.json').write_text(json.dumps(case,indent=2),encoding='utf-8')
        suite.append(case);(out/'suite.json').write_text(json.dumps(dict(cases=suite),indent=2),encoding='utf-8')
        p.enabled=False;m.renderFrame();assert not p.getStats()['hasOccupancy']
        m.removeGraph(graph);print('TRAVERSAL_CASE_PASS',scene,cell,flush=True)
print('TRAVERSAL_SUITE_PASS',len(suite),flush=True)
exit()
