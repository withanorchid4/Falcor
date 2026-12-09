"""Check GPU entry routing and GI-off metal direct-light equivalence."""
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build/final-gather-python'))
import numpy as np
import OpenEXR

def read(directory, tag, output):
    paths = list(directory.glob(tag + '.' + output + '.*.exr'))
    assert len(paths) == 1, (tag, output, paths)
    with OpenEXR.File(str(paths[0])) as image:
        channels = image.channels()
        pixels = (channels['RGBA'].pixels[..., :3] if 'RGBA' in channels else channels['RGB'].pixels).copy()
    assert pixels.shape == (120, 160, 3) and np.isfinite(pixels).all()
    return pixels

def check(directory):
    directory = Path(directory)
    records = json.loads((directory / 'complete.json').read_text())
    assert len(records) == 20
    assert len({r['tag'] for r in records}) == 20
    for record in records:
        tag, name = record['tag'], record['name']
        reconstructed = read(directory, tag, 'Reconstruct.color')
        accumulated = read(directory, tag, 'Accumulate.output')
        assert reconstructed.max() > 0
        np.testing.assert_array_equal(reconstructed, accumulated)
        if record['mode'] != 'Traditional':
            np.testing.assert_array_equal(read(directory, tag, name + '.color'), reconstructed)
        assert record['count'] == int(record['enabled'] and record['mode'] != 'KajiyaRTDGI')
    metal = {}
    for backend, name in [('RTXGIDDGI', 'DDGI'), ('LumenWorldCache', 'WorldCache'), ('SHaRC', 'WorldCache'), ('Kajiya', 'WorldCache')]:
        traditional = read(directory, 'metal-' + backend + '-Traditional', name + '.color')
        screen_probe = read(directory, 'metal-' + backend + '-ScreenProbeGather', name + '.color')
        assert traditional.max() > .01, 'metal fixture must contain a direct highlight'
        np.testing.assert_array_equal(traditional, screen_probe)
        metal[backend] = float(screen_probe.max())
    print('PASS: 20 entry transition stages and 4 metal direct-light comparisons; peaks:', metal)

if __name__ == '__main__':
    check(sys.argv[1])
