"""CPU binary32 oracle for global manual interpolation. Does not execute/validate GPU shaders."""
import argparse
import json
import math
import struct
from pathlib import Path


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def interpolate(uv, dims, corners):
    q = [min(float(n - 1), max(0., f32(f32(u * n) - .5))) for u, n in zip(uv, dims)]
    base = [min(n - 2, math.floor(x)) for x, n in zip(q, dims)]
    frac = [f32(x - b) for x, b in zip(q, base)]
    total = 0.
    ideal = 0.
    for k, c in enumerate(corners):
        # lerp(1-f,f,delta), with delta exactly zero/one, as the production shader.
        w = [f if (k >> a) & 1 else f32(1. - f) for a, f in enumerate(frac)]
        weight = f32(f32(w[0] * w[1]) * w[2])
        total = f32(total + f32(c * weight))
        ideal += c * w[0] * w[1] * w[2]
    return total, ideal, base, frac


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('probe_manifest', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    manifest = json.loads(args.probe_manifest.read_text())
    records = []
    for job in manifest['jobs']:
        uv = [struct.unpack('<f', struct.pack('<I', x))[0] for x in job['uv_bits']]
        value, ideal, base, frac = interpolate(uv, manifest['dimensions'], job['corners'])
        expected = job['manual_f32_nonfused']
        # Recorded oracle's reduction order is the same; this asserts bitwise binary32 agreement.
        records.append(dict(name=job['name'], value=value, expected=expected,
                            ideal=ideal, base=base, frac=frac, passed=value == expected))
    boundary = []
    for uv, expected_base, expected_frac in [([.5/128]*3, [0]*3, [0.]*3),
                                            ([127.5/128]*3, [126]*3, [1.]*3),
                                            ([-1.]*3, [0]*3, [0.]*3),
                                            ([2.]*3, [126]*3, [1.]*3)]:
        value, ideal, base, frac = interpolate(uv, [128]*3, [float(k) for k in range(8)])
        boundary.append(dict(uv=uv, base=base, frac=frac, value=value,
                             passed=base == expected_base and frac == expected_frac and value == ideal))
    failures = sum(not r['passed'] for r in records + boundary)
    args.output.write_text(json.dumps(dict(kind='CPU binary32 arithmetic oracle; not GPU execution',
                                         records=records, boundary=boundary, failures=failures), indent=2))
    print(f'CPU interpolation jobs={len(records)} boundaries={len(boundary)} failures={failures}')
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
