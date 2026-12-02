"""Score a native validation run against existing matched PT. No rendering."""
from pathlib import Path
import argparse
import json
import statistics
import sys
import hashlib

R = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(R / 'build/final-gather-python'))
import numpy as np
import OpenEXR
import flip_evaluator
from PIL import Image

parser = argparse.ArgumentParser()
parser.add_argument('directory', type=Path)
args = parser.parse_args()
D = args.directory
meta = json.loads((D / 'complete.json').read_text(encoding='utf-8'))
assert not (D / 'failure.txt').exists()
B = R / 'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures'

def read(directory, tag, channel):
    files = list(directory.glob(tag + '.' + channel + '.*.exr'))
    assert len(files) == 1, (tag, channel, files)
    channels = OpenEXR.File(str(files[0])).channels()
    pixels = channels['RGB'].pixels if 'RGB' in channels else channels['RGBA'].pixels[:, :, :3]
    assert np.isfinite(pixels).all(), str(files[0])
    return np.ascontiguousarray(pixels, dtype=np.float32)

ref = read(B, 'pt-base-a-65536', 'Accumulate.output')
normal = read(B, 'mask-base', 'Visibility.normW')
mask = np.linalg.norm(normal, axis=-1) > .5
weights = np.array([.2126, .7152, .0722])
ref_lum = ref @ weights
power = float(np.mean(ref[mask].astype(np.float64) ** 2))
exposure = 1 / max(float(np.percentile(ref_lum[mask], 99)), 1e-10)
_, _, flip_parameters = flip_evaluator.evaluate(ref, ref, 'HDR', applyMagma=False,
                                              parameters={'ppd': 67, 'tonemapper': 'ACES'})

def png(pixels, name):
    v = np.maximum(pixels * exposure, 0)
    v = np.clip(v * (2.51 * v + .03) / (v * (2.43 * v + .59) + .14), 0, 1)
    v = np.where(v <= .0031308, 12.92 * v, 1.055 * v ** (1 / 2.4) - .055)
    Image.fromarray(np.uint8(v * 255 + .5)).save(D / (name + '.png'))

reference_files = list(B.glob('pt-base-a-65536.Accumulate.output.*.exr'))
reference_manifest = {str(path.relative_to(R)): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in reference_files}
out = {'protocol': meta, 'reference_spp': 65536, 'reference_file_hashes': reference_manifest,
       'reference_metadata_note': 'Reused prior a-sequence checkpoint at 65536 spp, not prior protocol total across sequences. Original elapsed/seed metadata not independently verified here. No new PT; independent noise qualification not performed.',
       'new_pt_seconds': 0,
       'reference_noise_qualified': False, 'captures': {}, 'gpu': {}}
for frame in sorted({1, meta['accumulation'] // 2, meta['accumulation']}):
    tag = 'amd-native-' + str(frame)
    x = read(D, tag, 'ValidationAccumulate.output')
    assert np.array_equal(read(D, tag, 'Visibility.normW'), normal), 'Reference normal mismatch'
    if list(B.glob('mask-base.Visibility.posW.*.exr')):
        assert np.array_equal(read(D, tag, 'Visibility.posW'), read(B, 'mask-base', 'Visibility.posW'))
    mse = float(np.mean((x[mask].astype(np.float64) - ref[mask]) ** 2))
    flip = flip_evaluator.evaluate(ref, x, 'HDR', applyMagma=False,
                                   parameters=flip_parameters.copy())[0][:, :, 0]
    out['captures'][str(frame)] = {'mse': mse, 'relative_l2': float(np.sqrt(mse / power)),
        'hdr_flip': float(flip[mask].mean()),
        'luminance_ratio': float((x @ weights)[mask].mean() / ref_lum[mask].mean()),
        'reference_normals_bitwise_equal': True}
    png(x, tag)
for batch in json.loads((D / 'amd-native-timing.json').read_text(encoding='utf-8')):
    for key, value in batch['events'].items():
        records = value.get('records', [])
        if key.endswith('/gpu_time') and len(records) > 4:
            out['gpu'].setdefault(key, []).append(statistics.median(records[4:]))
out['gpu'] = {key: {'batch_medians_ms': values, 'median_ms': statistics.median(values)}
              for key, values in out['gpu'].items()}
png(ref, 'reference')
(D / 'native-metrics.json').write_text(json.dumps(out, indent=2), encoding='utf-8')
print(json.dumps(out, indent=2))
