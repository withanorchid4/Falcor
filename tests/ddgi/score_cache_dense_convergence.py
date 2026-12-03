"""CPU-only native cache-component convergence scoring using the WC scorer.

Each method is normalized by its OWN old-256 to final-256 response amplitude.
Kajiya excludes live direct: persistent incident SH * B * albedo only.
No claim of equal-order complete physical GI, no PT, no budget search.
"""
from pathlib import Path
import argparse
import json
import runpy

DEFAULT_BUDGET = {'sharc': 5, 'kajiya': 1}


def validate(meta):
    config = meta['config']
    method = config['method']
    if method not in DEFAULT_BUDGET:
        raise ValueError('Only native sharc/kajiya calibration is supported')
    if config.get('commonScaleEnabled') is not False or config.get('preserveLightHistory') is not True:
        raise ValueError('Calibration requires native scale and preserved light history')
    if config['samples'] != 64:
        # Historical tags say -64; do not silently score a different quadrature.
        raise ValueError('Calibration requires exactly 64 fixed training-step query directions')
    expected_frames = config['warmup'] + config['frames'] + config['settle'] + config['late_frames']
    if meta.get('normal_training_frames') != expected_frames:
        raise ValueError('Unexpected ordinary training-frame total')
    if sum(row['frames'] for row in meta['training']) != expected_frames:
        raise ValueError('Training-stage counters disagree')
    lookup = {row['tag']: row for row in meta['evaluations']}
    required_frames = {'old-64': config['warmup'], 'old-256': config['warmup'],
                       'old-64-alt': config['warmup']}
    final_frames = config['warmup'] + config['frames'] + config['settle']
    required_frames.update({tag: final_frames for tag in ('final-64', 'final-256', 'final-64-alt')})
    required_frames.update({tag: expected_frames for tag in ('late-64', 'late-256')})
    for step in range(1, config['frames'] + 1):
        required_frames[f'frame-{step:03d}-64'] = config['warmup'] + step
        if step in (32, 64, 128):
            required_frames[f'frame-{step:03d}-256'] = config['warmup'] + step
    for tag, frames in required_frames.items():
        row = lookup.get(tag)
        if row is None or row.get('training_frames') != frames:
            raise ValueError('Missing query or wrong ordinary-training frame: ' + tag)
        if row.get('samples') != (256 if tag.endswith('-256') else 64):
            raise ValueError('Wrong fixed quadrature sample count: ' + tag)
        if row.get('sequence') != (1 if tag.endswith('-alt') else 0):
            raise ValueError('Wrong fixed quadrature sequence: ' + tag)
    if any(not row.get('coverage_saved') for row in meta['evaluations']):
        raise ValueError('Missing synchronous coverage export')
    return config


def score(directory):
    directory = Path(directory)
    meta = json.loads((directory / 'complete.json').read_text(encoding='utf-8'))
    config = validate(meta)
    wc = runpy.run_path(str(Path(__file__).with_name('score_wc_dense_convergence.py')))
    result = wc['score'](directory)
    if not result['coverage']['all_measured']:
        raise ValueError('Every native query must include coverage')
    result.update(method=config['method'], budget=config['budget'],
                  budget_property=config['budget_property'],
                  reference='own final-256 native cache-component query after fixed settle budget',
                  component=config['component'],
                  normalization='own old-256 versus final-256 visible-surface linear RGB RMSE',
                  comparison_scope=config['comparison_scope'],
                  validation={'ordinary_training_frames': meta['normal_training_frames'],
                              'all_query_counters_unchanged': all(row['before'] == row['after']
                                                                for row in meta['evaluations']),
                              'fingerprint_check': meta['fingerprint_check']})
    (directory / 'metrics.json').write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    return result


def self_test():
    wc = runpy.run_path(str(Path(__file__).with_name('score_wc_dense_convergence.py')))
    wc['self_test']()
    config = {'method': 'sharc', 'budget': 5, 'commonScaleEnabled': False,
              'preserveLightHistory': True, 'samples': 64,
              'warmup': 8, 'frames': 4, 'settle': 8, 'late_frames': 64}
    tags = {tag: 8 for tag in ('old-64', 'old-256', 'old-64-alt')}
    tags.update({tag: 20 for tag in ('final-64', 'final-256', 'final-64-alt')})
    tags.update({tag: 84 for tag in ('late-64', 'late-256')})
    tags.update({f'frame-{step:03d}-64': 8 + step for step in range(1, 5)})
    records = [{'tag': tag, 'training_frames': frames, 'coverage_saved': True,
                'samples': 256 if tag.endswith('-256') else 64,
                'sequence': 1 if tag.endswith('-alt') else 0} for tag, frames in tags.items()]
    meta = {'config': config, 'normal_training_frames': 84,
            'training': [{'frames': 84}], 'evaluations': records}
    assert validate(meta) is config
    config['budget'] = 7  # A deliberate native budget change is not diagnostic.
    assert validate(meta) is config
    meta['normal_training_frames'] = 85
    try:
        validate(meta)
    except ValueError:
        pass
    else:
        raise AssertionError('Training counter mismatch accepted')
    print('Native calibration validation self-tests passed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif args.directory is None:
        parser.error('directory is required unless --self-test is used')
    else:
        result = score(args.directory.resolve())
        print(json.dumps({'method': result['method'], 'budget': result['budget'],
                          'convergence': result['convergence']}, indent=2))


if __name__ == '__main__':
    main()
