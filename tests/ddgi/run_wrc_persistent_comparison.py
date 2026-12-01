"""Sequential WRC A/B/B/A; no readbacks or captures inside timing windows."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/wrc-persistent-comparison')
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--scene', choices=['sponza', 'emerald', 'both'], default='both')
    parser.add_argument('--age', type=int, default=8)
    parser.add_argument('--warmup', type=int, default=1024)
    parser.add_argument('--timing', type=int, default=512)
    parser.add_argument('--quality-frames', type=int, default=2048)
    parser.add_argument('--screen-off', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = ROOT / 'build/windows-vs2022/bin/Release/Mogwai.exe'
    inputs = list((ROOT / 'Source/RenderPasses/RTXGIDDGI').glob('WorldRadianceCache*'))
    inputs += [ROOT / 'Source/RenderPasses/RTXGIDDGI' / n for n in ['RTXGIDDGI.cpp', 'RTXGIDDGI.h']]
    inputs += [exe.parent / 'plugins/RTXGIDDGI.dll', Path(__file__), Path(__file__).with_name('wrc_persistent_comparison.py')]
    manifest = {'base': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'sources': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
                'gpu': subprocess.check_output(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'], text=True).strip(),
                'runs': []}
    scenes = ['sponza', 'emerald'] if args.scene == 'both' else [args.scene]
    plan = [('smoke', {'smoke': True, 'persistent': True, 'scene': 'sponza', 'warmup': 64})] if args.smoke else [
        (f'{scene}-{i}-{label}', {'scene': scene, 'persistent': label == 'persistent', 'quality': i < 2,
                                'age': args.age, 'warmup': args.warmup, 'timing': args.timing,
                                'qualityFrames': args.quality_frames, 'screen': not args.screen_off})
        for scene in scenes for i, label in enumerate(['baseline', 'persistent', 'persistent', 'baseline'])]
    for tag, case in plan:
        target = out / tag
        target.mkdir(exist_ok=False)
        env = os.environ.copy()
        env.update(WRC_PERSISTENT_OUTPUT=str(target), WRC_PERSISTENT_CASE=json.dumps(case),
                   FALCOR_MEDIA_FOLDERS=str(ROOT / 'media'))
        command = [str(exe), '--headless', '--device-type', 'd3d12', '--script',
                   str(ROOT / 'tests/ddgi/wrc_persistent_comparison.py'), '--width', '320' if args.smoke else '1920',
                   '--height', '240' if args.smoke else '1080', '--logfile', str(target / 'mogwai.log')]
        print('Running ' + tag, flush=True)
        with (target / 'console.log').open('w', encoding='utf-8') as stream:
            result = subprocess.run(command, env=env, cwd=exe.parent, stdout=stream, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
        manifest['runs'].append({'tag': tag, 'case': case, 'command': command, 'exitCode': result.returncode})
        (out / 'run.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        if result.returncode or (target / 'failure.txt').exists() or not (target / 'complete.json').exists():
            raise RuntimeError('Worker failed: ' + str(target))
        print('Passed ' + tag, flush=True)


if __name__ == '__main__':
    main()
