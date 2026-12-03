"""CPU-only cached-only dense WC scoring. No PT reference or GPU rendering.

RGB sums cache-hit contributions with zero misses, divided by all N directions.
Alpha identifies primary surfaces, independently of optional hit coverage.

python score_wc_dense_convergence.py NEW_RUN_DIRECTORY
Dependencies: numpy, OpenEXR, Pillow (project build/final-gather-python).
--self-test exercises pure numerical functions without EXR/Pillow imports.
"""
from pathlib import Path
import argparse
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[2]
HOST_PACKAGES = ROOT / 'build/final-gather-python'
if str(HOST_PACKAGES) not in sys.path:
    sys.path.insert(0, str(HOST_PACKAGES))


def first_sustained(values, threshold=0.1, count=3):
    """Return the first 1-based frame of a consecutive qualifying window."""
    for start in range(len(values) - count + 1):
        if all(math.isfinite(v) and v <= threshold for v in values[start:start + count]):
            return start + 1
    return None


def qualification(amplitude, floor, drift, diagnostic, candidate, threshold=0.1):
    reasons = []
    if not math.isfinite(amplitude) or amplitude <= 0:
        reasons.append('zero_or_invalid_response_amplitude')
    if floor is None or floor > threshold:
        reasons.append('sampling-integration limited')
    if drift is None or drift > threshold:
        reasons.append('endpoint_drift_exceeds_threshold')
    if diagnostic:
        reasons.append('diagnostic_configuration')
    if candidate is None:
        reasons.append('no_three_frame_crossing')
    return {'qualified': not reasons, 'reasons': reasons,
            't90_frames': candidate if not reasons else None,
            'observed_crossing_frames': candidate}


def score(directory):
    import numpy as np
    import OpenEXR
    from PIL import Image

    meta = json.loads((directory / 'complete.json').read_text(encoding='utf-8'))
    if meta.get('status') != 'complete':
        raise ValueError('Run is incomplete')
    if not meta.get('fingerprint_check', {}).get('unchanged'):
        raise ValueError('Missing or failed read-only fingerprint validation')
    records = meta['evaluations']
    lookup = {row['tag']: row for row in records}
    if len(lookup) != len(records):
        raise ValueError('Duplicate evaluation tags')
    if any(not row.get('counters_unchanged') or row['before'] != row['after'] for row in records):
        raise ValueError('Dense evaluator changed native counters/properties')
    config = meta['config']
    count = config['frames']
    required = ['old-64', 'old-256', 'old-64-alt', 'final-64', 'final-256',
                'final-64-alt', 'late-64', 'late-256']
    required += [f'frame-{i:03d}-64' for i in range(1, count + 1)]
    if any(tag not in lookup for tag in required):
        raise ValueError('Missing required dense evaluation')
    images = {}
    mask = None
    expected_shape = (config['h'], config['w'])
    for tag, row in lookup.items():
        if Path(row['path']).name != row['path']:
            raise ValueError('Evaluation path must be a basename')
        channels = OpenEXR.File(str(directory / row['path'])).channels()
        if 'RGBA' in channels:
            pixels = np.asarray(channels['RGBA'].pixels)
        elif all(key in channels for key in ('R', 'G', 'B', 'A')):
            pixels = np.stack([channels[key].pixels for key in ('R', 'G', 'B', 'A')], axis=-1)
        else:
            raise ValueError('Dense EXR requires surface alpha mask: ' + tag)
        if pixels.shape != (*expected_shape, 4) or not np.isfinite(pixels).all():
            raise ValueError('Invalid dense RGBA dimensions/values: ' + tag)
        alpha = pixels[:, :, 3]
        if not np.all((alpha == 0) | (alpha == 1)):
            raise ValueError('Dense alpha must be binary surface-hit mask: ' + tag)
        current_mask = alpha == 1
        if mask is None:
            mask = current_mask
            if not mask.any():
                raise ValueError('Empty surface mask')
        elif not np.array_equal(mask, current_mask):
            raise ValueError('Surface mask changed between evaluations: ' + tag)
        images[tag] = np.ascontiguousarray(pixels[:, :, :3], dtype=np.float64)

    coverage_images = {}
    coverage_records = {}
    for tag, row in lookup.items():
        coverage_path = directory / (Path(row['path']).stem + '-coverage.exr')
        if not coverage_path.is_file():
            coverage_records[tag] = {'measured': False, 'reason': 'coverage EXR missing'}
            continue
        channels = OpenEXR.File(str(coverage_path)).channels()
        if 'R' in channels:
            coverage = np.asarray(channels['R'].pixels, dtype=np.float64)
        elif 'RGB' in channels:
            # Native Bitmap expands R32Float to RGB when exporting EXR.
            coverage = np.asarray(channels['RGB'].pixels[..., 0], dtype=np.float64)
        else:
            raise ValueError('Coverage EXR requires red channel=cacheHitCount/N: ' + tag)
        if coverage.shape != expected_shape or not np.isfinite(coverage).all():
            raise ValueError('Invalid coverage dimensions/values: ' + tag)
        if np.any((coverage < 0) | (coverage > 1)):
            raise ValueError('Coverage must lie in [0,1]: ' + tag)
        values = coverage[mask]
        coverage_images[tag] = coverage
        coverage_records[tag] = {'measured': True, 'surface_mean': float(values.mean()),
                                 'surface_quantiles': dict(zip(('p0', 'p5', 'p25', 'p50', 'p75', 'p95', 'p100'),
                                                               map(float, np.percentile(values, [0, 5, 25, 50, 75, 95, 100]))))}
    coverage_previous = 'old-64'
    for i in range(1, count + 1):
        tag = f'frame-{i:03d}-64'
        if tag in coverage_images and coverage_previous in coverage_images:
            delta = (coverage_images[tag] - coverage_images[coverage_previous])[mask]
            coverage_records[tag].update(previous_tag=coverage_previous,
                                         surface_mean_change=float(delta.mean()),
                                         surface_mean_absolute_change=float(np.abs(delta).mean()),
                                         surface_change_rmse=float(np.sqrt(np.mean(delta ** 2))))
        else:
            coverage_records[tag]['adjacent_change_measured'] = False
        coverage_previous = tag

    def rmse(a, b):
        return float(np.sqrt(np.mean(np.square((a - b)[mask]), dtype=np.float64)))

    final = images['final-256']
    amplitude = rmse(images['old-256'], final)

    def normalized(value):
        return value / amplitude if amplitude > 0 else None

    floor_pairs = {'old_64_vs_256': ('old-64', 'old-256'),
                   'final_64_vs_256': ('final-64', 'final-256'),
                   'old_alt64_vs_64': ('old-64-alt', 'old-64'),
                   'final_alt64_vs_64': ('final-64-alt', 'final-64'),
                   'old_alt64_vs_256': ('old-64-alt', 'old-256'),
                   'final_alt64_vs_256': ('final-64-alt', 'final-256')}
    floors = {name: rmse(images[a], images[b]) for name, (a, b) in floor_pairs.items()}
    for i in (32, 64, 128):
        if f'frame-{i:03d}-256' in images:
            floors[f'frame_{i}_64_vs_256'] = rmse(images[f'frame-{i:03d}-64'], images[f'frame-{i:03d}-256'])
    floor = max(floors.values())
    drift = rmse(images['late-256'], final)
    curve = []
    previous = images['old-64']
    for i in range(1, count + 1):
        tag = f'frame-{i:03d}-64'
        image = images[tag]
        error = rmse(image, final)
        row = {'frame': i, 'rmse_vs_final256': error, 'normalized_rmse': normalized(error),
               'adjacent_rmse': rmse(image, previous),
               'normalized_adjacent_rmse': normalized(rmse(image, previous)),
               'query_wall_seconds': lookup[tag]['query_wall_seconds']}
        dense_tag = f'frame-{i:03d}-256'
        if dense_tag in images:
            row.update(rmse_256_vs_final256=rmse(images[dense_tag], final),
                       quadrature_64_vs_256=rmse(image, images[dense_tag]))
        curve.append(row)
        previous = image
    normalized_errors = [row['normalized_rmse'] for row in curve]
    candidate = first_sustained(normalized_errors) if amplitude > 0 else None
    result = {'reference': 'final-256 cached-only dense WC query, after fixed settle budget',
              'rgb_semantics': 'sum cache-hit contributions; zero for misses; divide by all N directions',
              'coverage': {'semantics': 'R=cacheHitCount/N over primary surfaces; independent of surface mask',
                           'all_measured': len(coverage_images) == len(lookup),
                           'measured_evaluations': len(coverage_images),
                           'records': coverage_records},
              'new_pt_seconds': 0, 'config': config, 'surface_pixels': int(mask.sum()),
              'metrics_mask': 'binary dense primary-surface alpha, checked equal for every EXR',
              'rmse_definition': 'sqrt(mean over visible-surface pixels and linear RGB channels)',
              'response_amplitude_rmse': amplitude, 'quadrature_rmse': floors,
              'precision_floor_rmse': floor, 'precision_floor_over_amplitude': normalized(floor),
              'precision_interpretation': 'Fixed 64-direction quadrature is sampling-integration limited; alternate sequence is a sensitivity check, not random noise.',
              'late256_endpoint_drift_rmse': drift, 'late256_drift_over_amplitude': normalized(drift),
              'late64_vs_late256_rmse': rmse(images['late-64'], images['late-256']),
              'threshold': 0.1, 'consecutive_frames': 3,
              'convergence': qualification(amplitude, normalized(floor), normalized(drift),
                                           config['diagnostic'], candidate),
              'curve': curve,
              'timing_label': 'offline query wall cost including device synchronization',
              'query_wall_seconds_total': sum(row['query_wall_seconds'] for row in records),
              'render_wall_seconds_total': sum(row['render_wall_seconds'] for row in meta['training'])}

    # Every error heatmap shares [0, old-to-final RGB RMS amplitude] in linear units.
    # The historical Magma LUT is explicitly requested; the mask PNG carries no LUT.
    lut_path = Path(__file__).with_name('magma_palette.json')
    lut = np.asarray(json.loads(lut_path.read_text(encoding='utf-8'))['rgb'], dtype=np.uint8)
    if lut.shape != (256, 3):
        raise ValueError('Invalid historical Magma LUT')
    png = directory / 'images'
    png.mkdir(exist_ok=False)
    Image.fromarray(mask.astype(np.uint8) * 255).save(png / 'surface-mask.png')
    # A grayscale ramp legend accompanies the numeric scale in metrics.json.
    Image.fromarray(np.repeat(lut[None, :, :], 16, axis=0)).save(png / 'magma-legend.png')
    tags = ['old-64', 'final-64', 'final-256', 'late-256']
    tags += [f'frame-{i:03d}-64' for i in sorted({1, min(32, count), min(64, count), count})]
    if candidate is not None:
        tags.append(f'frame-{candidate:03d}-64')
    exposure = float(np.percentile(final[mask], 99))
    exposure = max(exposure, np.finfo(np.float64).tiny)
    scale = max(amplitude, np.finfo(np.float64).tiny)
    for tag in dict.fromkeys(tags):
        image = images[tag]
        display = np.clip(np.maximum(image, 0) / exposure, 0, 1) ** (1 / 2.2)
        display[~mask] = 0
        Image.fromarray(np.rint(display * 255).astype(np.uint8)).save(png / (tag + '.png'))
        error_map = np.sqrt(np.mean(np.square(image - final), axis=-1))
        colors = lut[np.rint(np.clip(error_map / scale, 0, 1) * 255).astype(np.uint8)]
        colors[~mask] = 0
        Image.fromarray(colors).save(png / (tag + '-error-magma.png'))
    result['images'] = {'directory': 'images', 'representative_tags': list(dict.fromkeys(tags)),
                        'display_linear_white': exposure, 'display_gamma': 2.2,
                        'heatmap_range_linear_rgb_rmse': [0, amplitude],
                        'heatmap_clipped_above_max': True, 'heatmap_lut': 'magma_palette.json',
                        'legend': 'magma-legend.png', 'legend_left': 0, 'legend_right': amplitude,
                        'surface_mask': 'surface-mask.png'}
    (directory / 'metrics.json').write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    return result


def self_test():
    assert first_sustained([0.3, 0.1, 0.09, 0.08]) == 2
    assert first_sustained([0.09, 0.2, 0.09, 0.09]) is None
    assert first_sustained([0.1, 0.1, 0.1]) == 1
    assert first_sustained([0.1, float('nan'), 0.1]) is None
    assert qualification(1, .01, .01, False, 2)['t90_frames'] == 2
    assert not qualification(1, .11, .01, False, 2)['qualified']
    assert not qualification(1, .01, .11, False, 2)['qualified']
    assert not qualification(1, .01, .01, True, 2)['qualified']
    assert not qualification(0, None, None, False, None)['qualified']
    print('Pure-function self-tests passed')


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
        print(json.dumps(result['convergence'], indent=2))


if __name__ == '__main__':
    main()
