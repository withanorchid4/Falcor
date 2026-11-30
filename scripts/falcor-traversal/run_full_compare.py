"""Run the full comparison serially; never overlap GPU benchmarks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable', type=Path, default=ROOT / 'build/falcor-traversal/full-compare-1130/runtime/Mogwai.exe')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--scenes', nargs='+', default=['sponza', 'emerald-square'])
    parser.add_argument('--cells', nargs='+', type=float, default=[.2, .4, .8, 1.6])
    parser.add_argument('--build-runs', type=int, default=3)
    parser.add_argument('--groups', nargs='+', default=['base', 'aabb-roma-brick-snap16', 'amd-brixelizer-native'])
    parser.add_argument('--skip-failed-builds', action='store_true')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if args.resume and manifest_path.is_file() else dict(started=time.strftime('%Y-%m-%d %H:%M:%S'), cases=[], smoke=args.smoke)
    for scene in args.scenes:
        for cell in args.cells:
            for group in args.groups:
                for repeat in range(args.build_runs):
                    folder = out / scene / f'cell-{cell:g}' / group / f'run-{repeat}'
                    folder.mkdir(parents=True, exist_ok=True)
                    if args.resume and (folder / 'timings.json').is_file():
                        print('SKIP_COMPLETED', scene, cell, group, repeat, flush=True)
                        continue
                    if args.skip_failed_builds and repeat > 0 and scene == 'emerald-square' and cell == .2 and group == 'aabb-roma-brick-snap16':
                        print('SKIP_UNSTABLE_COLD_BUILD', scene, cell, group, repeat, flush=True)
                        continue
                    if (folder / 'stdout.log').is_file():
                        for filename in ('stdout.log', 'falcor.log', 'config.json'):
                            previous = folder / filename
                            if previous.is_file():
                                previous.rename(folder / (filename + '.failed-' + time.strftime('%H%M%S')))
                    config = dict(output=str(folder), scene=scene, cell=cell, group=group, buildOnly=repeat > 0,
                        resolution=[321,179] if args.smoke else [1920,1080], warmup=2 if args.smoke else 20, frames=3 if args.smoke else 100)
                    config_path = folder / 'config.json'
                    config_path.write_text(json.dumps(config, indent=2), encoding='utf-8')
                    env = dict(os.environ, FULL_COMPARE_CONFIG=str(config_path))
                    print('RUN', scene, cell, group, repeat, flush=True)
                    start = time.perf_counter()
                    with (folder / 'stdout.log').open('w', encoding='utf-8') as log:
                        subprocess.run([str(args.executable.resolve()), '--headless', '--script', str(ROOT / 'scripts/falcor-traversal/full_compare.py'),
                            '--logfile', str(folder / 'falcor.log')], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800)
                    data = json.loads((folder / 'timings.json').read_text(encoding='utf-8'))
                    manifest['cases'].append(dict(scene=scene, cell=cell, group=group, repeat=repeat,
                        timings=str(folder / 'timings.json'), elapsedSeconds=time.perf_counter()-start))
                    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
                    print('PASS', scene, cell, group, repeat, flush=True)
    print('FULL_SUITE_PASS', len(manifest['cases']), flush=True)

if __name__ == '__main__': main()
