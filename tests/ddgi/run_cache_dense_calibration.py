"""Host launcher: one selected native cache calibration budget, no automatic scan.

Example: python run_cache_dense_calibration.py --method sharc --output NEW_DIR
--smoke changes only warmup/settle/response frames to 8/8/4 (diagnostic).
Does not launch PT, alter global timestep, or interact with the UI.
"""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUDGET = {'sharc': 5, 'kajiya': 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--method', choices=tuple(DEFAULT_BUDGET), required=True)
    parser.add_argument('--budget', type=int)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    budget = DEFAULT_BUDGET[args.method] if args.budget is None else args.budget
    if not 1 <= budget <= (32 if args.method == 'sharc' else 64):
        parser.error('budget outside native supported range (SHaRC 1..32, Kajiya 1..64)')
    output = args.output.resolve()
    if output.exists():
        parser.error('output must be a new directory')
    executable = ROOT / 'build/windows-vs2022/bin/Release/Mogwai.exe'
    if not executable.is_file():
        parser.error('Release Mogwai executable is missing')
    output.parent.mkdir(parents=True, exist_ok=True)
    # Make CLI runs deterministic: stale shell overrides must not silently change
    # the formal defaults. Direct Mogwai invocation still supports CACHE_DENSE_*.
    env = {key: value for key, value in os.environ.items() if not key.startswith('CACHE_DENSE_')}
    env.update(CACHE_DENSE_METHOD=args.method, CACHE_DENSE_BUDGET=str(budget),
               CACHE_DENSE_OUTPUT=str(output))
    if args.smoke:
        env.update(CACHE_DENSE_WARMUP='8', CACHE_DENSE_SETTLE='8', CACHE_DENSE_FRAMES='4')
    command = [str(executable), '--headless', '--width=1920', '--height=1080',
               '--script=' + str(Path(__file__).with_name('cache_dense_convergence.py')),
               '--logfile=' + str(output.with_name(output.name + '.mogwai.log'))]
    console = output.with_name(output.name + '.console.log')
    with console.open('x', encoding='utf-8') as log:
        result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
    if result.returncode:
        raise RuntimeError(f'Mogwai failed ({result.returncode}); see {console}')
    subprocess.run([sys.executable, '-I', str(Path(__file__).with_name('score_cache_dense_convergence.py')),
                    str(output)], check=True, timeout=1200)
    metrics = json.loads((output / 'metrics.json').read_text(encoding='utf-8'))
    print(json.dumps({'method': args.method, 'budget': budget,
                      'diagnostic': metrics['config']['diagnostic'],
                      'convergence': metrics['convergence'], 'metrics': str(output / 'metrics.json')}, indent=2))


if __name__ == '__main__':
    main()
