"""Mogwai normal-Present workload; no Python renderFrame loop and no PT.

Required GI_BENCH_OUTPUT (new absolute directory), GI_BENCH_SCENE (absolute),
GI_BENCH_METHOD (one of worldcache,sharc,kajiya,amdgi12). GI_BENCH_SUN optionally
selects the exact DirectionalLight name (Atrium Sun / Day). Same 1080p scene,
lighting, GI, normal correction, accumulator and output graph as benchmark timing;
no normW/posW exports. GI_BENCH_WARMUP/ACCUM are recorded by the shared config,
but NEVER drive Python rendering here. External ngfx must wait 8192 actual
Present events before official capture; this script does not claim to count them.

Returns to Mogwai's normal Present loop, internal profiler disabled (PIX markers
remain). complete.json means SETUP complete only, NOT trace completed; snapshot
hashes are verified at setup end. There is no shutdown callback/input verification
at trace end: external orchestration must rehash input-hashes.json after capture.
Errors write failure.txt and exit(1). Successful setup must NOT call exit(0), since
that would kill the Present loop. No screenshot IO or profiler capture in Python.
"""
from pathlib import Path
import runpy
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
output = None
try:
    helpers = runpy.run_path(str(Path(__file__).with_name('four_gi_scene_benchmark.py')),
                             run_name='four_gi_helpers')
    output = helpers['new_output']()
    config = helpers['configuration'](single=True)
    start = time.perf_counter()
    manifest = helpers['snapshot_inputs'](output, config)
    m.resizeFrameBuffer(1920, 1080)
    graph = helpers['make_graph'](config['methods'][0], auxiliary=False, accumulating=True)
    m.addGraph(graph)
    m.setActiveGraph(graph)
    m.loadScene(config['scene'])
    lighting = helpers['configure_scene'](m, config)
    m.profiler.enabled = False
    helpers['verify_inputs'](output, manifest)
    helpers['write_json'](output / 'complete.json', {
        'stage': 'setup complete; normal Present loop begins after script return',
        'config': config, 'lighting': lighting, 'initial': helpers['state'](m, graph),
        'cpu_setup_seconds': time.perf_counter() - start,
        'shader_compilation': 'deferred to normal rendering; not included in cpu_setup_seconds',
        'internal_profiler_enabled': False, 'external_present_warmup': 8192,
        'trace_completed': False, 'exit_policy': 'return without exit on successful setup',
        'end_input_verification': 'external runner must rehash input-hashes.json after trace'})
except BaseException:
    error = traceback.format_exc()
    if output is not None:
        (output / 'failure.txt').write_text(error, encoding='utf-8')
    else:
        sys.stderr.write(error)
    exit(1)
    raise
