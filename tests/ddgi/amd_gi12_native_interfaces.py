"""Mogwai runtime checks for native/common switching, resize and update policy.
No PT. AMD_NATIVE_INTERFACE_OUTPUT names a new output directory.
"""
from falcor import *
from pathlib import Path
import json
import os
import runpy
import sys
import traceback

R = Path(__file__).resolve().parents[2]
O = Path(os.environ['AMD_NATIVE_INTERFACE_OUTPUT'])
O.mkdir(parents=True, exist_ok=False)
records = []

def record(stage, p):
    records.append({'stage': stage, 'properties': dict(p.properties), 'stats': dict(p.stats)})
    (O / 'progress.json').write_text(json.dumps(records, indent=2), encoding='utf-8')

def frames(count):
    for _ in range(count):
        renderFrame()

try:
    sys.path.insert(0, str(R / 'scripts'))
    factory = runpy.run_path(str(R / 'scripts/CacheNativeComparison.py'))['render_graph_CacheNativeComparison']
    g = factory('wc', compact=True)
    g.markOutput('WorldCache.diffuseRadianceHitDist')
    g.updatePass('Accumulate', {'enabled': False})
    m.addGraph(g)
    m.setActiveGraph(g)
    m.loadScene(str(R / 'scripts/scenes/SponzaLambert.pyscene'))
    m.clock.pause()
    m.scene.animated = False
    m.scene.getLight('Atrium Point').active = False
    m.scene.getLight('Atrium Sun').intensity = float3(50.)
    p = g.getPass('WorldCache')
    frames(2)
    half = g.getOutput('WorldCache.diffuseRadianceHitDist')
    assert (half.width, half.height) == (480, 272), (half.width, half.height)
    record('compiled WC half', p)
    p.set_properties({'amdGI12': True, 'amdGI12NativeGather': True,
                      'amdGI12BucketBits': 10, 'amdGI12TilesPerBucketBits': 3,
                      'useRTXDI': True})
    frames(16)
    props = dict(p.properties)
    assert props['amdGI12NativeGather'] and not props['halfResolutionGather'] and not props['finalGather']
    assert props['useRTXDI'] is False
    full = g.getOutput('WorldCache.diffuseRadianceHitDist')
    assert (full.width, full.height) == (960, 544), (full.width, full.height)
    record('hot switched native full', p)
    m.frameCapture.outputDir = str(O)
    m.frameCapture.captureAllOutputs = False
    m.frameCapture.baseFilename = 'interfaces-native'
    m.frameCapture.capture()
    try:
        p.set_properties({'updateEnabled': False})
    except Exception as error:
        records.append({'stage': 'native freeze rejected', 'message': str(error)})
    else:
        raise AssertionError('native update=false was silently accepted')
    p.set_properties({'updateEnabled': True, 'enableGI': False})
    frames(2)
    record('native GI off renders', p)
    p.set_properties({'enableGI': True, 'amdGI12Multibounce': False})
    frames(8)
    no_multi_bytes = dict(p.stats)['amdGI12AllocatedBytes']
    record('multibounce disabled', p)
    p.set_properties({'amdGI12Multibounce': True})
    frames(8)
    multi_bytes = dict(p.stats)['amdGI12AllocatedBytes']
    assert multi_bytes > no_multi_bytes, (multi_bytes, no_multi_bytes)
    record('multibounce enabled', p)
    p.set_properties({'amdGI12NativeGather': False, 'commonCacheGather': True,
                      'finalGather': True, 'halfResolutionGather': True})
    frames(8)
    half = g.getOutput('WorldCache.diffuseRadianceHitDist')
    assert (half.width, half.height) == (480, 272), (half.width, half.height)
    record('hot switched common half', p)
    m.frameCapture.outputDir = str(O)
    m.frameCapture.captureAllOutputs = False
    m.frameCapture.baseFilename = 'interfaces-common-final'
    m.frameCapture.capture()
    (O / 'complete.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
except BaseException:
    (O / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
