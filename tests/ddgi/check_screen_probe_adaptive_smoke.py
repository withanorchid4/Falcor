"""Validate adaptive coverage and energy against a unit-radiance enclosure."""
import argparse
import json
import math
from pathlib import Path
from check_rtxdi_results import read_exr


def check(out):
    assert not (out / 'failure.txt').exists(), (out / 'failure.txt').read_text()
    records = json.loads((out / 'complete.json').read_text())
    assert len(records) == 24
    assert len({r['tag'] for r in records}) == 24
    assert {(r['backend'], r['stage']) for r in records} == {
        (backend, stage) for backend in ('RTXGIDDGI', 'LumenWorldCache', 'SHaRC', 'Kajiya')
        for stage in ('uniform', 'adaptive', 'resize', 'exhausted', 'disabled', 'return')}
    report = []
    for record in records:
        tag, name, stats = record['tag'], record['name'], record['stats']
        def read(channel):
            paths = list(out.glob(f'{tag}.{name}.{channel}.*.exr'))
            assert len(paths) == 1, (tag, channel, paths)
            w, h, data = read_exr(paths[0])
            assert [w, h] == record['dimensions']
            return data
        reflectance, indirect = read('diffuseReflectance'), read('indirect')
        size = len(reflectance) // 3
        surface = [i for i in range(size) if reflectance[i] > .1]
        assert len(surface) > 20, (tag, 'missing test geometry')
        dark = sum(indirect[i] < .01 for i in surface)
        background = [i for i in range(size) if reflectance[i] < .1]
        assert max(abs(indirect[c * size + i]) for c in range(3) for i in background) < 1e-6
        stage = record['stage']
        if stage == 'uniform':
            assert stats['screenProbeAdaptiveCount'] == 0
            assert dark == len(surface), (tag, 'negative control must reproduce black strip')
        elif stage == 'disabled':
            assert stats['screenProbeAllocatedBytes'] == 0
            assert stats['screenProbeAdaptiveCount'] == 0
            assert dark == len(surface)
        elif stage == 'exhausted':
            assert stats['screenProbeAdaptiveCount'] == 1
            assert stats['screenProbeAdaptiveOverflow'] > 0
            assert stats['screenProbeUnsupportedPixels'] > 0
        else:
            assert stats['screenProbeAdaptiveCount'] > 0
            assert stats['screenProbeAdaptiveOverflow'] == 0
            assert stats['screenProbeUnsupportedPixels'] == 0
            assert dark == 0, (tag, 'adaptive placement left black pixels', dark)
            error = max(abs(indirect[c * size + i] - .5) for c in range(3) for i in surface)
            assert error < 1e-4, (tag, 'incorrect irradiance/albedo', error)
        assert stats['screenProbeAdaptiveCount'] <= stats['screenProbeAdaptiveCapacity']
        assert stats['screenProbeAdaptive8Count'] + stats['screenProbeAdaptive4Count'] == stats['screenProbeAdaptiveCount']
        if stage != 'disabled':
            assert record['accumulatedFrameCount'] == 1, (tag, 'history was not reset')
            w, h = record['dimensions']
            uniform = ((w+15)//16) * ((h+15)//16)
            capacity = math.ceil(uniform * record['properties']['screenProbeAdaptiveAllocationFraction'])
            assert stats['screenProbeAdaptiveCapacity'] == capacity
            cells = sum(((w+f-1)//f) * ((h+f-1)//f) for f in (8, 4))
            assert stats['screenProbeAllocatedBytes'] == (uniform+capacity)*48 + cells*4 + 24
        report.append({'tag': tag, 'surfacePixels': len(surface), 'blackPixels': dark,
                       'adaptiveProbes': stats['screenProbeAdaptiveCount'],
                       'adaptive8': stats['screenProbeAdaptive8Count'], 'adaptive4': stats['screenProbeAdaptive4Count'],
                       'overflow': stats['screenProbeAdaptiveOverflow'],
                       'unsupported': stats['screenProbeUnsupportedPixels']})
    (out / 'checked.json').write_text(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.output), indent=2))
