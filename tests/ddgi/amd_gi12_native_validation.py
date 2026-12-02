"""Drive native AMD GI in Mogwai; saved matched PT only, no PT rendering.

AMD_NATIVE_OUTPUT must name a new directory. Optional AMD_NATIVE_WARMUP,
AMD_NATIVE_ACCUMULATION and AMD_NATIVE_BUCKET_BITS control explicit budgets.
"""
from falcor import *
from pathlib import Path
import json
import os
import runpy
import sys
import time
import traceback

R = Path(__file__).resolve().parents[2]
O = Path(os.environ['AMD_NATIVE_OUTPUT'])
O.mkdir(parents=True, exist_ok=False)
info = {'scene': 'SponzaLambert', 'resolution': [1920, 1080],
        'sunIntensity': 50, 'pointActive': False, 'new_pt_seconds': 0,
        'reference': 'existing matched pt-base-a-65536', 'runs': {},
        'started': time.time(), 'notes': ['Native screen-probe consumer; not common FG',
        'Static scene only; default resource budgets are not equal across algorithms']}

def progress(stage):
    info['stage'] = stage
    (O / 'progress.json').write_text(json.dumps(info, indent=2), encoding='utf-8')

def frames(count):
    for _ in range(count):
        renderFrame()

try:
    sys.path.insert(0, str(R / 'scripts'))
    factory = runpy.run_path(str(R / 'scripts/AmdGI12.py'))['render_graph_AmdGI12']
    g = factory(bucket_bits=int(os.environ.get('AMD_NATIVE_BUCKET_BITS', '14')), tile_bits=4,
                common_fg=False)
    names = ('GI', 'WorldCache')
    p = None
    for name in names:
        try:
            p = g.getPass(name)
            if p is not None:
                pass_name = name
                break
        except Exception:
            pass
    assert p is not None, 'AMD graph has no GI pass'
    g.updatePass('Visibility', {'adjustShadingNormals': True})
    p.set_properties({'amdGI12Diagnostics': False, 'primaryShadingNormalCorrection': True,
                      'amdGI12Multibounce': os.environ.get('AMD_NATIVE_MULTIBOUNCE', '1') != '0'})
    g.addPass(createPass('AccumulatePass', {'enabled': False, 'autoReset': False,
                                          'precisionMode': 'SingleCompensated'}), 'ValidationAccumulate')
    g.addEdge(pass_name + '.color', 'ValidationAccumulate.input')
    # Display the same accumulated native image; prune the factory accumulator.
    g.removeEdge('Accumulate.output', 'Display.src')
    g.addEdge('ValidationAccumulate.output', 'Display.src')
    g.unmarkOutput('Accumulate.output')
    for channel in ('ValidationAccumulate.output', 'Visibility.normW', 'Visibility.posW'):
        g.markOutput(channel)
    m.addGraph(g)
    m.setActiveGraph(g)
    progress('scene loading and initial shader compilation')
    prepare_start = time.time()
    m.loadScene(str(R / 'scripts/scenes/SponzaLambert.pyscene'))
    m.clock.pause()
    m.scene.animated = False
    m.scene.getLight('Atrium Point').active = False
    m.scene.getLight('Atrium Sun').active = True
    m.scene.getLight('Atrium Sun').intensity = float3(50.)
    m.frameCapture.outputDir = str(O)
    m.frameCapture.captureAllOutputs = False
    # Preserve the exact implementation for interpreting this run later.
    import hashlib
    import shutil
    source_files = list((R / 'Source/RenderPasses/RTXGIDDGI').glob('AmdGI12*'))
    source_files += [R / 'Source/RenderPasses/RTXGIDDGI' / name
                     for name in ('RTXGIDDGI.cpp', 'RTXGIDDGI.h', 'RTXGIDDGI.rt.slang')]
    source_files += [R / 'scripts/AmdGI12.py', Path(__file__).resolve()]
    manifest = {}
    for source_file in source_files:
        relative = source_file.relative_to(R)
        target = O / 'inputs' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, target)
        manifest[str(relative)] = hashlib.sha256(source_file.read_bytes()).hexdigest()
    (O / 'input-hashes.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    frames(2)
    info['preparation_seconds'] = time.time() - prepare_start
    p.reset()
    warmup = int(os.environ.get('AMD_NATIVE_WARMUP', '2048'))
    accumulation = int(os.environ.get('AMD_NATIVE_ACCUMULATION', '4096'))
    assert warmup >= 0 and accumulation >= 2
    info.update(warmup=warmup, accumulation=accumulation)
    progress('warmup')
    frames(warmup)
    acc = g.getPass('ValidationAccumulate')
    acc.enabled = True
    acc.reset()
    progress('accumulating')
    checkpoints = {1, accumulation // 2, accumulation}
    for frame in range(1, accumulation + 1):
        renderFrame()
        if frame in checkpoints:
            m.frameCapture.baseFilename = 'amd-native-' + str(frame)
            m.frameCapture.capture()
            progress('accumulated ' + str(frame))
    camera = m.scene.camera
    properties = dict(p.properties)
    assert properties.get('amdGI12NativeGather') is True, properties
    assert properties.get('amdGI12') is True, properties
    assert properties.get('finalGather') is False, properties
    assert properties.get('halfResolutionGather') is False, properties
    info['runs']['amd-native'] = {'properties': properties, 'stats': dict(p.stats),
        'camera': {'position': [camera.position.x, camera.position.y, camera.position.z],
                   'target': [camera.target.x, camera.target.y, camera.target.z],
                   'focalLength': camera.focalLength, 'frameHeight': camera.frameHeight}}
    for channel in ('Visibility.normW', 'Visibility.posW'):
        g.unmarkOutput(channel)
    frames(1)
    m.profiler.enabled = True
    frames(32)
    batches = []
    for _ in range(3):
        m.profiler.start_capture()
        frames(128)
        batches.append(m.profiler.end_capture())
    m.profiler.enabled = False
    (O / 'amd-native-timing.json').write_text(json.dumps(batches), encoding='utf-8')
    info['input_changes_during_run'] = [relative for relative, digest in manifest.items()
        if hashlib.sha256((R / relative).read_bytes()).hexdigest() != digest]
    assert not info['input_changes_during_run'], info['input_changes_during_run']
    info['elapsed_seconds'] = time.time() - info['started']
    progress('complete')
    (O / 'complete.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
except BaseException:
    (O / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
