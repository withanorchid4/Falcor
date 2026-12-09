"""Validate metadata before importing image dependencies; no empty-run false PASS."""
from pathlib import Path
import argparse, json, sys
BACKENDS = ('RTXGIDDGI', 'LumenWorldCache', 'SHaRC', 'Kajiya')
STAGES = ('traditional', 'rtdgi', 'rtdgi-gi-off', 'rtdgi-gi-on', 'rtdgi-resize',
          'restored', 'rtdgi-legacy', 'restored-legacy')


def validate_records(records):
    assert len(records) == 8, 'expected eight runs'
    identities = [(r['backend'], r['enabled']) for r in records]
    assert len(set(identities)) == 8, 'duplicate run'
    assert set(identities) == {(b, enabled) for b in BACKENDS for enabled in (True, False)}, 'backend/enabled coverage'
    for record in records:
        assert type(record['enabled']) is bool
        assert [s['stage'] for s in record['stages']] == list(STAGES), 'stage coverage/order'
        for stage in record['stages']:
            assert {'properties', 'stats', 'accumulatedFrameCount'} <= stage.keys(), 'missing persisted evidence'
            properties, stats = stage['properties'], stage['stats']
            assert {'finalGatherMode', 'kajiyaRTDGI', 'enableGI'} <= properties.keys(), 'missing mode evidence'
            assert {'kajiyaRTDGIStageMask', 'kajiyaRTDGIHistoryValid', 'kajiyaRTDGIAllocatedTextureBytes'} <= stats.keys(), 'missing lifecycle evidence'
            rtdgi = stage['stage'].startswith('rtdgi')
            gi = stage['stage'] != 'rtdgi-gi-off'
            assert properties['finalGatherMode'] == ('KajiyaRTDGI' if rtdgi else 'Traditional')
            assert properties['kajiyaRTDGI'] is rtdgi
            assert properties['enableGI'] is gi
            filtered = rtdgi and gi
            assert stats['kajiyaRTDGIStageMask'] == (131071 if filtered else 0)
            assert type(stats['kajiyaRTDGIHistoryValid']) is bool
            if filtered:
                assert stats['kajiyaRTDGIHistoryValid'] is True
                assert stats['kajiyaRTDGIAllocatedTextureBytes'] > 0
            elif not rtdgi:
                assert stats['kajiyaRTDGIAllocatedTextureBytes'] == 0
                assert stats['kajiyaRTDGIHistoryValid'] is False
            assert type(stage['accumulatedFrameCount']) is int
            assert stage['accumulatedFrameCount'] == (0 if filtered or not record['enabled'] else 1)
    return sum(len(r['stages']) for r in records)


def check(directory):
    records = json.loads((directory / 'complete.json').read_text(encoding='utf-8'))
    stage_count = validate_records(records)
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'build/final-gather-python'))
    import numpy as np
    import OpenEXR
    image_count = 0
    for record in records:
        backend = record['backend']
        name = 'DDGI' if backend == 'RTXGIDDGI' else 'WorldCache'
        resized = False
        for stage in record['stages']:
            tag = backend + ('-on-' if record['enabled'] else '-off-') + stage['stage']
            if stage['stage'] == 'rtdgi-resize': resized = True
            images = {}
            for output in (name + '.color', 'Reconstruct.color', 'Accumulate.output'):
                files = list(directory.glob(tag + '.' + output + '.*.exr'))
                assert len(files) == 1, (tag, output, files)
                with OpenEXR.File(str(files[0])) as image:
                    channels = image.channels()
                    pixels = channels['RGBA'].pixels[..., :3].copy() if 'RGBA' in channels else channels['RGB'].pixels.copy()
                assert np.isfinite(pixels).all(), (tag, output, 'nonfinite')
                assert pixels.max() > 0, (tag, output, 'black')
                assert pixels.shape[:2] == ((181, 321) if resized else (180, 320)), (tag, pixels.shape)
                images[output] = pixels
                image_count += 1
            filtered = stage['stage'].startswith('rtdgi') and stage['stage'] != 'rtdgi-gi-off'
            assert stage['accumulatedFrameCount'] == (0 if filtered or not record['enabled'] else 1)
            if stage['stage'].startswith('rtdgi'):
                np.testing.assert_array_equal(images[name + '.color'], images['Reconstruct.color'])
            if filtered:
                np.testing.assert_array_equal(images[name + '.color'], images['Accumulate.output'])
            elif not record['enabled'] or stage['stage'] in ('rtdgi-gi-off', 'restored', 'restored-legacy'):
                # First frame after leaving bypass must restart history, even autoReset=false/Stop.
                np.testing.assert_array_equal(images['Reconstruct.color'], images['Accumulate.output'])
    assert image_count == stage_count * 3
    print(f'PASS: {len(records)} runs, {stage_count} stages, {image_count} images')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    check(parser.parse_args().directory)
