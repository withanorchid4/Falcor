"""Full traversal rerun inside Mogwai. Config: FULL_COMPARE_CONFIG.
Dense-compatible modes share cached structures and randomized rounds. Native and
brick-local ROMA run in separate processes because switching releases all data.
"""
import json
import os
import random
import time
from pathlib import Path
from falcor import RenderGraph, createPass, float3

ROOT = Path(__file__).resolve().parents[2]
BASE = [('sdf', 'sdf', 1)] + [(f'sdf-{w}', 'sdf-enhanced', w) for w in (1.1, 1.2, 1.4, 1.6)] + [
    (a, a, 1) for a in ('dda', 'dda-absolute', 'hdda', 'hdda-packed-legacy', 'hdda-packed',
    'fast-hdda', 'fast-hdda-vvgi', 'roma-snap', 'roma-nosnap', 'hwrt', 'brixelizer',
    'brixelizer-dense', 'brixelizer-atlas-8', 'brixelizer-dense-manual', 'brixelizer-atlas-manual')]
config = json.loads(Path(os.environ['FULL_COMPARE_CONFIG']).read_text(encoding='utf-8'))
out = Path(config['output']); out.mkdir(parents=True, exist_ok=True)
scene, cell, group = config['scene'], config['cell'], config['group']
algorithms = BASE if group == 'base' else [(group, group, 1)]
width, height = config.get('resolution', [1920, 1080])
warmup, frames = config.get('warmup', 20), config.get('frames', 100)
build_only = config.get('buildOnly', False)
m.resizeFrameBuffer(width, height); m.clock.pause()
m.loadScene(str(ROOT / 'scripts/scenes' / ('Sponza.pyscene' if scene == 'sponza' else 'EmeraldSquare.pyscene')))
camera = json.loads((ROOT / 'build/roma-comparison' / scene / 'cell-0.2/comparison.json').read_text())['camera']
cam = m.scene.camera
cam.position = float3(*camera['position']); cam.target = float3(*camera['target']); cam.up = float3(*camera['up'])
cam.focalLength = camera['focalLength']; cam.frameHeight = camera['frameHeight']
graph = RenderGraph('FullTraversalComparison')
p = createPass('RayTraversalExperiment', {'cellSize': cell, 'synchronousTiming': True})
graph.addPass(p, 'Experiment'); graph.markOutput('Experiment.color'); graph.markOutput('Experiment.result'); m.addGraph(graph)
m.renderFrame(); assert not p.enabled
p.enabled = True
build = {}
for name, algorithm, omega in algorithms:
    p.algorithm = algorithm; p.setOmega(omega)
    start = time.perf_counter()
    for attempt in range(100):
        m.renderFrame(); stats = p.getStats(); assert p.enabled, stats
        if stats['status'] == 'Ready': break
    else: raise RuntimeError(str(stats))
    build[name] = dict(stats=stats, readyWallMs=(time.perf_counter() - start) * 1000)
    print('FULL_BUILD', scene, cell, name, flush=True)
# Native asynchronous voxelization needs convergence before steady-state timing.
# Keep updates enabled, as in the previous native benchmark; updateMs is separate.
if group == 'amd-brixelizer-native':
    for _ in range(120):
        m.renderFrame(); stats = p.getStats(); assert p.enabled and stats['status'] == 'Ready', stats
samples = {name: [] for name, _, _ in algorithms}
if not build_only:
    rng = random.Random(2014)
    for iteration in range(warmup + frames):
        order = algorithms.copy(); rng.shuffle(order)
        for name, algorithm, omega in order:
            p.algorithm = algorithm; p.setOmega(omega)
            m.renderFrame(); stats = p.getStats()
            assert p.enabled and stats['status'] == 'Ready', stats
            assert stats['buildCount'] == build[algorithms[-1][0]]['stats']['buildCount'], 'Unexpected rebuild'
            if iteration >= warmup:
                samples[name].append({k: stats[k] for k in ('traceMs', 'visualizeMs', 'steadyPassMs', 'nativeUpdateMs') if k in stats})
        if iteration in (warmup - 1, warmup + frames - 1): print('FULL_ROUND', iteration, flush=True)
    for name, algorithm, omega in algorithms:
        p.algorithm = algorithm; p.setOmega(omega); m.renderFrame()
        p.saveResults(str(out / (name + '.bin')))
    if group == 'base':
        p.algorithm = 'sdf'; p.setOmega(1); m.renderFrame()
        m.frameCapture.outputDir = str(out); m.frameCapture.baseFilename = 'sdf-preview'; m.frameCapture.capture()
result = dict(scene=scene, cell=cell, group=group, resolution=[width, height], camera=camera,
    warmup=warmup, frames=frames, seed=2014, buildOnly=build_only, nativeConvergenceFrames=120 if group == 'amd-brixelizer-native' else 0,
    algorithms=[a[0] for a in algorithms], samples=samples, build=build, grid=p.getStats())
(out / 'timings.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
p.enabled = False; m.renderFrame()
print('FULL_COMPARE_PASS', scene, cell, group, flush=True)
exit()
