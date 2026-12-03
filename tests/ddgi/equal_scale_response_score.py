"""Host-only equal-scale response scoring (NumPy/OpenEXR, never imports Mogwai).

Usage: python -I tests/ddgi/equal_scale_response_score.py RUN_DIR [RUN_DIR ...]
Optional --output PATH writes a combined report; otherwise prints JSON to stdout.
Dependencies are loaded from build/final-gather-python. No PT, GPU, plots, or
budget optimization. Uses actual FrameCapture EXR glob results, rejecting missing
or ambiguous matches. Geometry is fixed and verified across all response/steady
captures. GI-only first-three Reconstruct+indirectOnly exports are validated by
checking unfilteredColor is zero; AMD uses native color, not half-FG indirect.

Primary metric is RGB linear-HDR surface RMSE to newmean64, normalized by
RMSE(oldmean64,newmean64). T90 requires THREE consecutive nonoverlapping 4-frame
windows <= .1, reports the first window's end, with >last endpoint censored.
Late eight independent 4-frame windows estimate a MATCHED-window noise floor
against newmean64. If floor exceeds .1 amplitude, qualification is noise-limited:
raw crossing remains a candidate, NEVER a qualified T90. Subtracted squared-floor
residual and old-to-new projection are diagnostics only, not substitutes for T90.
64-vs-64 RMSE is separately recorded, never used as the 4-frame noise floor.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build/final-gather-python'))
import numpy as np
import OpenEXR


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_rgb(path):
    with OpenEXR.File(str(path)) as image:
        channels = image.channels()
        if 'RGB' in channels:
            value = channels['RGB'].pixels.copy()
        elif 'RGBA' in channels:
            value = channels['RGBA'].pixels[..., :3].copy()
        elif all(key in channels for key in 'RGB'):
            value = np.stack([channels[key].pixels for key in 'RGB'], axis=-1)
        else:
            raise ValueError('No RGB channels in ' + str(path))
    if value.ndim != 3 or value.shape[-1] != 3 or not np.isfinite(value).all():
        raise ValueError('Invalid/nonfinite RGB in ' + str(path))
    return value


def resolve_capture(directory, row, channel):
    # Capture suffixes vary with global frame index; do not assume `.0.exr`.
    base = row['baseFilename']
    found = sorted(path for path in directory.glob(base + '.*.exr')
                   if path.name.startswith(base + '.' + channel + '.') or
                   path.name == base + '.' + channel + '.exr')
    if len(found) != 1:
        raise ValueError(f'Expected one {base}/{channel} EXR, found {found}')
    return found[0]


def rmse(a, b, mask):
    delta = a[mask].astype(np.float64) - b[mask].astype(np.float64)
    return float(np.sqrt(np.mean(delta * delta)))


def first_crossing(windows, key, threshold=.1, consecutive=3):
    for index in range(len(windows) - consecutive + 1):
        group = windows[index:index + consecutive]
        if any(b['start_frame'] != a['end_frame'] + 1 for a, b in zip(group, group[1:])):
            raise ValueError('Noncontiguous response windows')
        if all(row[key] <= threshold for row in group):
            return group[0]['end_frame']
    return None


def response_metrics(old, new, new_second, noise, windows, mask):
    amplitude = rmse(old, new, mask)
    if not np.isfinite(amplitude) or amplitude <= 1e-12:
        raise ValueError('old-new GI amplitude is zero/unmeasurable')
    noise_errors = [rmse(image, new, mask) for image in noise]
    if len(noise_errors) != 8:
        raise ValueError('Require eight matched steady 4-frame noise windows')
    # RMS of matched-window errors estimates the actual E[||4mean-new64||^2].
    floor = float(np.sqrt(np.mean(np.square(noise_errors))))
    precision_limited = floor > .1 * amplitude
    direction = old[mask].astype(np.float64) - new[mask].astype(np.float64)
    direction_power = float(np.sum(direction * direction))
    rows = []
    for start, end, image in windows:
        error = rmse(image, new, mask)
        residual = image[mask].astype(np.float64) - new[mask].astype(np.float64)
        rows.append({'start_frame': start, 'end_frame': end, 'rmse': error,
                     'normalized_rmse': error / amplitude,
                     'noise_corrected_normalized_rmse_diagnostic':
                         float(np.sqrt(max(error * error - floor * floor, 0.))) / amplitude,
                     'old_new_direction_residual_coefficient_diagnostic':
                         float(np.sum(residual * direction)) / direction_power})
    endpoint_drift = rmse(new, new_second, mask)
    endpoint_limited = endpoint_drift > .1 * amplitude
    precision_limited = precision_limited or endpoint_limited
    raw = first_crossing(rows, 'normalized_rmse')
    corrected = first_crossing(rows, 'noise_corrected_normalized_rmse_diagnostic')
    last = rows[-1]['end_frame']
    return {'metric': 'linear RGB RMSE on fixed surface mask',
            'amplitude_rmse_old64_new64': amplitude, 'threshold_rmse': .1 * amplitude,
            'late_64_vs_64_rmse': endpoint_drift,
            'endpoint_drift_exceeds_threshold': endpoint_limited,
            'matched_4_vs_64_noise_rmse': floor,
            'matched_4_vs_64_noise_normalized': floor / amplitude,
            'matched_noise_window_rmse': noise_errors,
            'measurement_precision_limited': precision_limited,
            'noise_model': 'RMS of eight late 4-frame errors to newmean64; temporal correlation not assumed absent',
            't90_raw_candidate_frames': raw,
            't90_frames': raw if not precision_limited else None,
            't90_status': 'endpoint-unqualified' if endpoint_limited else ('noise-limited' if precision_limited else ('censored' if raw is None else 'measured')),
            'raw_censored': raw is None, 'censored_after_frame': last if raw is None else None,
            'confirmation_windows': 3, 'confirmation_delay_frames': 8,
            'noise_corrected_t90_diagnostic_frames': corrected,
            'noise_correction_qualifies_t90': False, 'windows': rows}


def parse_timing(payload):
    result = {}
    if not isinstance(payload, list) or len(payload) != 3:
        raise ValueError('Expected three formal profiler batches')
    for index, batch in enumerate(payload):
        for name, event in batch['events'].items():
            if not name.endswith('/gpu_time'):
                continue
            values = np.asarray(event['records'], dtype=np.float64)
            if values.ndim != 1 or len(values) <= 4 or not np.isfinite(values).all() or (values < 0).any():
                raise ValueError('Invalid profiler records for ' + name)
            result.setdefault(name, []).append({'batch': index, 'record_count': len(values),
                                                'discarded_prefix': 4,
                                                'median_ms': float(np.median(values[4:])),
                                                'mean_ms': float(np.mean(values[4:]))})
    if not result:
        raise ValueError('No GPU profiler events')
    return {name: {'batches': rows, 'median_of_batch_medians_ms':
                   statistics.median(row['median_ms'] for row in rows)}
            for name, rows in result.items()}


def score_run(directory):
    directory = Path(directory).resolve()
    meta = load_json(directory / 'complete.json')
    if meta.get('stage') != 'complete':
        raise ValueError('Run is not complete: ' + str(directory))
    config = meta['config']
    results, files = {}, []
    shared_geometry = None
    for method, run in meta['runs'].items():
        captures = {row['label']: row for row in run['captures']}
        if len(captures) != len(run['captures']):
            raise ValueError('Duplicate capture labels')
        for name in ('oldmean', 'newmean', 'newmean-second'):
            if captures[name]['accumulated_frames'] != 64:
                raise ValueError('Steady means must contain 64 frames')
        geometry = None
        images = {}
        zero_max = 0.
        # Keep only color images needed for scoring; steady-color is separately
        # retained by driver for reuse PT and must NOT enter GI response metrics.
        for label, row in captures.items():
            if label == 'steady-color':
                continue
            resolved = {}
            for channel in ('Accumulate.output', 'Visibility.normW', 'Visibility.posW'):
                path = resolve_capture(directory, row, channel)
                resolved[channel] = read_rgb(path)
                files.append({'method': method, 'label': label, 'channel': channel,
                              'file': path.name, 'sha256': file_hash(path)})
            norm = resolved['Visibility.normW']
            pos = resolved['Visibility.posW']
            current = (norm, pos)
            if geometry is None:
                geometry = current
            elif any(a.shape != b.shape or a.dtype != b.dtype or a.tobytes() != b.tobytes()
                     for a, b in zip(geometry, current)):
                raise ValueError(method + ': geometry changed at ' + label)
            if method != 'amdgi12':
                path = resolve_capture(directory, row, 'WorldCache.unfilteredColor')
                direct = read_rgb(path)
                zero_max = max(zero_max, float(np.max(np.abs(direct))))
                files.append({'method': method, 'label': label, 'channel': 'WorldCache.unfilteredColor',
                              'file': path.name, 'sha256': file_hash(path)})
            images[label] = resolved['Accumulate.output']
            if images[label].shape != norm.shape or pos.shape != norm.shape:
                raise ValueError('Mismatched image/geometry shapes')
        if zero_max > 1e-6:
            raise ValueError(f'{method}: indirectOnly unfilteredColor is not zero: {zero_max}')
        if shared_geometry is None:
            shared_geometry = geometry
        elif any(a.shape != b.shape or a.dtype != b.dtype or a.tobytes() != b.tobytes()
                 for a, b in zip(shared_geometry, geometry)):
            raise ValueError('Methods do not share exact camera/geometry')
        norm, _ = geometry
        mask = np.linalg.norm(norm.astype(np.float64), axis=-1) > .5
        if not mask.any():
            raise ValueError('Empty surface mask')
        windows = []
        for label, row in captures.items():
            if label.startswith('response-'):
                if row['accumulated_frames'] != 4 or row['response_end'] - row['response_start'] != 3:
                    raise ValueError('Response must use disjoint four-frame means')
                windows.append((row['response_start'], row['response_end'], images[label]))
        windows.sort(key=lambda item: item[0])
        expected = list(range(4, config['response_frames'] + 1, 4))
        if [end for _, end, _ in windows] != expected or windows[0][0] != 1:
            raise ValueError('Missing/duplicate response windows')
        noise = [images[f'noise-{index:02d}'] for index in range(8)]
        if any(captures[f'noise-{index:02d}']['accumulated_frames'] != 4 for index in range(8)):
            raise ValueError('Noise windows must contain four frames')
        result = response_metrics(images['oldmean'], images['newmean'], images['newmean-second'],
                                  noise, windows, mask)
        result['first1frame_normalized_rmse'] = rmse(images['first1frame'], images['newmean'], mask) / result['amplitude_rmse_old64_new64']
        result['unfiltered_color_max_abs'] = zero_max if method != 'amdgi12' else None
        result['surface_pixels'] = int(mask.sum())
        result['state'] = {key: run.get(key) for key in ('initial', 'final', 'lighting', 'history_checks')}
        result['seconds'] = {key: value for key, value in run.items() if key.endswith('_seconds')}
        result['timing'] = parse_timing(load_json(directory / (method + '-timing.json')))
        result['timing_note'] = 'Exact scope keys only; never sum parent/child; separate Nsight not available in this driver'
        results[method] = result
    return {'directory': str(directory), 'config': config, 'methods': results,
            'started': meta['started'], 'finished': meta.get('finished'),
            'input_manifest_sha256': file_hash(directory / 'input-hashes.json'),
            'captures': files, 'pt_seconds': 0,
            'interpretation': 'No automatic budget tuning. Compare qualified T90 only; raw candidates and corrected diagnostics are not noise-qualified.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', type=Path, nargs='+')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    report = {'protocol': 'equal-scale-step-response-v1',
              'runs': [score_run(directory) for directory in args.directories]}
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(text + '\n', encoding='utf-8')
    else:
        print(text)
    return report


if __name__ == '__main__':
    main()
