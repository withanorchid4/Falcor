"""Explicit second-stage host: all three readonly cache query benchmarks, both scenes.

Requires main experiment complete.json for both scenes before any GPU launch.
Does not build, run PT, or modify the existing main experiment helper.
"""
from pathlib import Path
import argparse
import json
import os
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SCENES = [('sponza', 'SponzaLambert.pyscene'), ('emerald', 'EmeraldSquareLambert.pyscene')]
METHODS = ('worldcache', 'sharc', 'kajiya')


def validate_completed_main(directory):
    for scene, _ in SCENES:
        path = directory / scene / 'complete.json'
        if not path.is_file():
            raise ValueError('Main experiment must finish first: missing ' + str(path))
        json.loads(path.read_text(encoding='utf-8'))


def validate_common_inputs(records):
    for scene, _ in SCENES:
        selected = [record for record in records if record['scene'] == scene]
        if len(selected) != len(METHODS):
            raise ValueError('Incomplete backend matrix: ' + scene)
        checks = {(r['result']['inputChecksum'], r['result']['queries'], r['result']['validQueries']) for r in selected}
        if len(checks) != 1:
            raise ValueError('Backends did not receive bit-identical common query records: ' + scene)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main-output', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--smoke', action='store_true', help='8 training frames only, diagnostic; still requires completed main')
    args = parser.parse_args()
    validate_completed_main(args.main_output.resolve())
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    summary = []
    for scene, filename in SCENES:
        for method in METHODS:
            destination = output / (scene + '-' + method)
            env = {key: value for key, value in os.environ.items() if not key.startswith('CACHE_QUERY_')}
            env.update(CACHE_QUERY_SCENE=str(ROOT / 'scripts/scenes' / filename),
                       CACHE_QUERY_METHOD=method, CACHE_QUERY_OUTPUT=str(destination),
                       CACHE_QUERY_TRAIN='8' if args.smoke else '8192')
            command = [str(ROOT / 'build/windows-vs2022/bin/Release/Mogwai.exe'), '--headless',
                       '--width=1920', '--height=1080',
                       '--script=' + str(Path(__file__).with_name('cache_query_replay.py')),
                       '--logfile=' + str(output / (destination.name + '.mogwai.log'))]
            with (output / (destination.name + '.console.log')).open('x', encoding='utf-8') as log:
                process = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
            if process.returncode:
                raise RuntimeError(f'Query replay failed: {scene}/{method}: {process.returncode}')
            record = json.loads((destination / 'query-results.json').read_text(encoding='utf-8'))
            if record['status'] != 'complete' or not record['fingerprintUnchanged']:
                raise RuntimeError('Query replay validation failed: ' + str(destination))
            summary.append({'scene': scene, 'method': method, 'path': str(destination), 'result': record['result']})
    validate_common_inputs(summary)
    (output / 'query-summary.json').write_text(json.dumps({'diagnostic': args.smoke, 'runs': summary,
        'commonInputsMatch': True, 'scope': 'Separate generated cached-query replay; not normal FG timing. No baseline subtraction.'}, indent=2), encoding='utf-8')
    print('Completed separate query benchmark:', output / 'query-summary.json')


if __name__ == '__main__':
    main()
