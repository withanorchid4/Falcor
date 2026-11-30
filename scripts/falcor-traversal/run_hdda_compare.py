"""Run HDDA comparisons in isolated Falcor processes without overwriting old runs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--executable', type=Path, default=ROOT/'build/falcor-traversal/fast-hdda-vvgi-1127/runtime/Mogwai.exe')
    ap.add_argument('--output', type=Path, default=ROOT/'build/falcor-traversal/fast-hdda-vvgi-1127/comparison')
    ap.add_argument('--scenes', nargs='+', choices=['sponza', 'emerald-square'], default=['sponza', 'emerald-square'])
    ap.add_argument('--cells', nargs='+', type=float, default=[.2, .4, .8, 1.6])
    ap.add_argument('--resolution', nargs=2, type=int, default=[1920, 1080])
    ap.add_argument('--warmup', type=int, default=20)
    ap.add_argument('--frames', type=int, default=100)
    ap.add_argument('--algorithms', nargs='+', default=['dda', 'dda-absolute', 'hdda', 'hdda-packed', 'fast-hdda', 'fast-hdda-vvgi'])
    ap.add_argument('--debug-layer', action='store_true')
    args = ap.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    cases = []
    for scene in args.scenes:
        for cell in args.cells:
            folder = out/scene/f'cell-{cell:g}'
            if (folder/'timings.json').exists():
                raise FileExistsError(f'Choose a fresh output folder: {folder}')
            config = out/f'config-{scene}-{cell:g}.json'
            config.write_text(json.dumps(dict(output=str(folder), scene=scene, cell=cell,
                resolution=args.resolution, warmup=args.warmup, frames=args.frames, algorithms=args.algorithms)), encoding='utf-8')
            log = out/f'{scene}-{cell:g}.log'
            cmd = [str(args.executable.resolve()), '--headless']
            if args.debug_layer:
                cmd.append('--enable-debug-layer')
            cmd += ['--script', str(ROOT/'scripts/falcor-traversal/hdda_compare.py'), '--logfile', str(log.with_suffix('.falcor.log'))]
            print('RUN', scene, cell, flush=True)
            with log.open('w', encoding='utf-8') as f:
                subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, HDDA_COMPARE_CONFIG=str(config)), stdout=f, stderr=subprocess.STDOUT, check=True)
            cases.append(json.loads((folder/'timings.json').read_text(encoding='utf-8')))
            (out/'suite.json').write_text(json.dumps(dict(cases=cases, elapsedSeconds=time.time()-started), indent=2), encoding='utf-8')
            print('PASS', scene, cell, flush=True)

if __name__ == '__main__':
    main()
