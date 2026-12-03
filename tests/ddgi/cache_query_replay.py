"""Separate readonly cached-query microbenchmark, never a normal-FG replacement.

Mogwai driver. The host must explicitly launch this AFTER the main experiment.
No PT; no training frames between repetitions. GPU timestamps include shader IO,
dispatch and UAV ordering. Copy baseline is separate, never subtracted from FG.
"""
from pathlib import Path
import hashlib
import json
import os
import runpy
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
BUDGETS = {'worldcache': {'worldCacheDownsample': 8},
           'sharc': {'sharcUpdateDownsample': 5},
           'kajiya': {'kajiyaUpdateStride': 6}}


def plain(value):
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if all(hasattr(value, axis) for axis in ('x', 'y', 'z')):
        return [getattr(value, axis) for axis in ('x', 'y', 'z', 'w') if hasattr(value, axis)]
    return value


def run(renderer, render_frame, quit_app):
    output = Path(os.environ['CACHE_QUERY_OUTPUT'])
    if not output.is_absolute():
        raise ValueError('CACHE_QUERY_OUTPUT must be absolute')
    output.mkdir(parents=True, exist_ok=False)
    info = {'status': 'initializing', 'new_pt_seconds': 0,
            'scope': 'readonly persistent cache lookup replay, not complete FG or GI',
            'input_conventions': 'pinhole centers; deterministic cosine Hammersley at A guide normal; geometric hemisphere test; robust geometric-normal ray origin; alpha-test triangle ray; explicit material LOD0 at B; WC/SHaRC oriented face normal, Kajiya guide normal',
            'limitations': 'Generated workload, not actual FG RNG capture. Excludes tracing/material evaluation/direct miss fallback; does not apply normal FG SHaRC footprint acceptance. Copy baseline not subtractable from FG. Kajiya persistent indirect only; WC/SHaRC cached outgoing total.',
            'timing': 'Fresh native GpuTimer/sample; batch average then sample median; includes input loads, output writes and UAV ordering; shader compilation, input generation, CPU readback/fingerprint excluded.'}

    def save():
        (output / 'query-results.json').write_text(json.dumps(plain(info), indent=2), encoding='utf-8')

    try:
        h = runpy.run_path(str(ROOT / 'tests/ddgi/four_gi_scene_benchmark.py'), run_name='query_helpers')
        method = os.environ['CACHE_QUERY_METHOD']
        config = {'scene': os.environ['CACHE_QUERY_SCENE'], 'sun_override': None,
                  'resolution': [1920, 1080], 'sun_intensity': 50, 'method': method,
                  'warmup': int(os.environ.get('CACHE_QUERY_TRAIN', '8192')),
                  'budget': BUDGETS[method], 'preserveLightHistory': True, 'commonScaleEnabled': False}
        info['config'] = config
        info['diagnostic'] = config['warmup'] != 8192
        renderer.resizeFrameBuffer(*config['resolution'])
        renderer.profiler.enabled = False
        graph = h['make_graph'](method, auxiliary=False, accumulating=False)
        cache = graph.getPass('WorldCache')
        expected = {'commonScaleEnabled': False, 'preserveLightHistory': True, **BUDGETS[method]}
        cache.set_properties(expected)
        for key, value in expected.items():
            if dict(cache.properties).get(key) != value:
                raise RuntimeError('Unexpected native property: ' + key)
        renderer.addGraph(graph)
        renderer.setActiveGraph(graph)
        renderer.loadScene(config['scene'])
        info['lighting'] = h['configure_scene'](renderer, config)
        render_frame()
        cache.reset()
        start = time.perf_counter()
        for _ in range(config['warmup']):
            render_frame()
        info['trainingWallSeconds'] = time.perf_counter() - start
        info['initial'] = plain(h['state'](renderer, graph))
        before = plain(dict(cache.cacheFingerprint))
        info['fingerprintBefore'] = before
        save()
        result = plain(dict(cache.benchmarkCacheQueries(width=320, height=180, samples=64,
                            sequence=0, warmups=8, repetitions=21, batch=8)))
        after = plain(dict(cache.cacheFingerprint))
        info.update(result=result, fingerprintAfter=after, fingerprintUnchanged=before == after)
        info['final'] = plain(h['state'](renderer, graph))
        if before != after:
            raise RuntimeError('Readonly query repetition changed native cache fingerprint')
        if info['initial'] != info['final']:
            raise RuntimeError('Query repetition changed scene/properties/stats')
        if not result['inputUnchanged'] or result['validQueries'] <= 0:
            raise RuntimeError('Invalid or mutated shared query records')
        info['sourceHashes'] = {}
        for path in (ROOT / 'Source/RenderPasses/RTXGIDDGI').glob('*'):
            if path.is_file() and path.suffix in ('.cpp', '.h', '.slang', '.slangh'):
                info['sourceHashes'][str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        for name in ('cache_query_replay.py', 'run_cache_query_replay.py', 'test_cache_query_replay.py'):
            path = Path(__file__).with_name(name)
            info['sourceHashes'][str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        info['status'] = 'complete'
        save()
    except Exception:
        info['status'] = 'failed'
        info['error'] = traceback.format_exc()
        save()
        raise
    finally:
        quit_app()


if 'm' in globals():
    run(m, renderFrame, exit)
