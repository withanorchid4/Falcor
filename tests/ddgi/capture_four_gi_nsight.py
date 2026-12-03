"""Capture one steady-state Nsight GPU Trace per scene/backend, serially.
Run from the host Python, not Mogwai. Reads a JSON config; no PT work.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

R = Path(__file__).resolve().parents[2]
NGFX = Path(r'C:\Program Files\NVIDIA Corporation\Nsight Graphics 2026.4.0\host\windows-desktop-nomad-x64\ngfx.exe')
EXE = R / 'build/windows-vs2022/bin/Release/Mogwai.exe'
METRICS = {
    'sm_throughput_pct': 'GPUTrace.sm__throughput.avg.pct_of_peak_sustained_elapsed',
    'vram_throughput_pct': 'dram__sectors.avg.pct_of_peak_sustained_elapsed',
    'l2_throughput_pct': 'GPUTrace.lts__throughput.avg.pct_of_peak_sustained_elapsed',
    'l2_hit_pct': 'lts__average_t_sector_hit_rate_realtime.pct',
    'rt_wait_warps_per_cycle': 'GPUTrace.PCSampler.tpc__warps_issue_stalled_long_scoreboard_pipe_rtcore.avg.per_cycle_elapsed',
    'memory_wait_warps_per_cycle': 'GPUTrace.PCSampler.tpc__warps_issue_stalled_long_scoreboard_pipe_l1tex.avg.per_cycle_elapsed',
    'barrier_wait_warps_per_cycle': 'GPUTrace.PCSampler.tpc__warps_issue_stalled_barrier.avg.per_cycle_elapsed',
}

def parse_capture(output):
    event_files = list(output.glob('*/D3DPERF_EVENTS.xls'))
    metric_files = list(output.glob('*/GPUTRACE_REGIMES.xls'))
    assert len(event_files) == len(metric_files) == 1, (event_files, metric_files)
    # Nsight uses .xls suffix for tab-separated UTF-8 exports, not binary Excel.
    events = []
    for row in csv.DictReader(event_files[0].read_text(encoding='utf-8-sig').splitlines(), delimiter='\t'):
        label = row['event_text']
        events.append({'name': label.strip(), 'indent': len(label)-len(label.lstrip()),
                       'ms': float(row['time_ms'])})
    scopes = []
    for row in csv.DictReader(metric_files[0].read_text(encoding='utf-8-sig').splitlines(), delimiter='\t'):
        values = {'path': row['flattened_event_name']}
        for key, column in METRICS.items():
            try:
                values[key] = float(row[column])
            except (KeyError, ValueError):
                values[key] = None
        scopes.append(values)
    traces = list(output.glob('*.ngfx-gputrace'))
    assert len(traces) == 1, traces
    return {'trace': str(traces[0]), 'events': events, 'hardware_scopes': scopes,
            'clock_policy': 'unaltered', 'captured_frames': 1,
            'measurement': 'Nsight GPU Trace single-frame ranges; separate from Falcor multi-frame timing'}

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('config', type=Path)
    parser.add_argument('--scene', default=None)
    parser.add_argument('--method', default=None)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    root = Path(config['output'])
    root.mkdir(parents=True, exist_ok=True)
    results = {}
    for scene in config['scenes']:
        if args.scene and scene['id'] != args.scene:
            continue
        for method in config['methods']:
            if args.method and method != args.method:
                continue
            output = root / scene['id'] / method
            output.mkdir(parents=True, exist_ok=False)
            env = dict(os.environ)
            env.update(GI_BENCH_SCENE=scene['path'], GI_BENCH_SUN=scene['sun'],
                       GI_BENCH_METHOD=method, GI_BENCH_OUTPUT=str(output/'workload'))
            if 'properties' in config:
                env['EQ_STATIC_PROPERTIES']=json.dumps(config['properties'].get(scene['id'],{}))
            workload_script=config.get('workload_script','four_gi_nsight.py')
            command = [str(NGFX), '--activity=GPU Trace Profiler', '--exe='+str(EXE),
                '--dir='+str(R), '--args=--width=1920 --height=1080 --script='+
                str(R/'tests/ddgi'/workload_script)+' --logfile='+str(output/'mogwai.log'),
                '--start-after-frames='+str(config.get('warmup_presents',8192)),
                '--limit-to-frames=1', '--max-duration-ms=1000', '--auto-export',
                '--set-gpu-clocks=unaltered', '--output-dir='+str(output)]
            (output/'launch.json').write_text(json.dumps({'command':command,
                'scene':scene,'method':method,'warmup_presents':config.get('warmup_presents',8192)},indent=2),encoding='utf-8')
            start = time.perf_counter()
            with (output/'capture-console.log').open('w',encoding='utf-8') as log:
                process = subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=900)
            assert process.returncode == 0, (scene['id'],method,process.returncode)
            manifest = json.loads((output/'workload/input-hashes.json').read_text(encoding='utf-8'))
            changed = [row['source'] for row in manifest
                       if hashlib.sha256(Path(row['source']).read_bytes()).hexdigest() != row['sha256']]
            (output/'trace-input-verification.json').write_text(json.dumps({'changed':changed},indent=2),encoding='utf-8')
            assert not changed, changed
            result = parse_capture(output)
            result.update(scene=scene['id'],method=method,elapsed_seconds=time.perf_counter()-start)
            (output/'nsight-summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            results[scene['id']+'/'+method] = result
            (root/'progress.json').write_text(json.dumps({'completed':list(results)},indent=2),encoding='utf-8')
            print(scene['id'],method,'capture complete',flush=True)
    (root/'capture-results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
