"""CPU validation of persisted GPU evidence. Does not launch Mogwai."""
import argparse
import json
from pathlib import Path
import sys

BACKENDS = ('RTXGIDDGI', 'LumenWorldCache', 'SHaRC', 'Kajiya')
STAGES = ('traditional', 'sp-first', 'rtdgi', 'sp-return', 'restored', 'sp-again',
          'sp-gi-off', 'sp-gi-on', 'sp-resize', 'final-restored')
PREFERENCES = ('finalGather', 'halfResolutionGather', 'restirGather', 'useRTXDI',
               'useWRC', 'commonCacheGather', 'gatherDiffuse', 'gatherSpecular')


def validate_records(records):
    assert isinstance(records, list) and len(records) == 8, 'expected eight runs'
    identities = []
    for record in records:
        assert type(record['enabled']) is bool, 'enabled must be bool'
        identities.append((record['backend'], record['enabled']))
    assert len(set(identities)) == 8, 'duplicate run'
    assert set(identities) == {(b, e) for b in BACKENDS for e in (True, False)}, 'backend/enabled coverage'
    for record in records:
        name = 'DDGI' if record['backend'] == 'RTXGIDDGI' else 'WorldCache'
        original = record['originalPreferences']
        assert set(original) == set(PREFERENCES), 'missing original preferences'
        assert all(type(v) is bool for v in original.values())
        assert [s['stage'] for s in record['stages']] == list(STAGES), 'stage coverage/order'
        previous_epoch = previous_count = previous_mode = None
        for stage in record['stages']:
            tag = stage['stage']
            mode = 'ScreenProbeGather' if tag.startswith('sp-') else 'KajiyaRTDGI' if tag == 'rtdgi' else 'Traditional'
            sp, rtdgi, gi = mode == 'ScreenProbeGather', mode == 'KajiyaRTDGI', tag != 'sp-gi-off'
            dimensions = [319, 179] if tag in ('sp-resize', 'final-restored') else [321, 181]
            assert stage['dimensions'] == dimensions, 'dimensions'
            assert stage['frames'] == (2 if tag == 'traditional' else 1), 'must capture first transition frame'
            props, stats, accum = stage['properties'], stage['stats'], stage['accumulationProperties']
            assert props['finalGatherMode'] == mode
            assert props['kajiyaRTDGI'] is rtdgi and props['enableGI'] is gi
            assert props['worldCache'] is (name == 'WorldCache')
            assert props['sharc'] is (record['backend'] == 'SHaRC')
            assert props['kajiya'] is (record['backend'] == 'Kajiya')
            for key in PREFERENCES:
                assert props[key] is original[key], ('preferences not restored/preserved', tag, key)
            assert stats['screenProbeGather'] is sp and stats['kajiyaRTDGI'] is rtdgi
            assert stats['worldCache'] is (name == 'WorldCache')
            assert stats['sharc'] is (record['backend'] == 'SHaRC')
            probe_dims = [(dimensions[0] + 15) // 16, (dimensions[1] + 15) // 16] if sp and gi else [0, 0]
            assert [stats['screenProbeWidth'], stats['screenProbeHeight']] == probe_dims
            uniform = probe_dims[0] * probe_dims[1]
            capacity = stats['screenProbeAdaptiveCapacity']
            map_cells = sum(((dimensions[0]+factor-1)//factor) * ((dimensions[1]+factor-1)//factor) for factor in (8, 4))
            expected_bytes = (uniform + capacity) * 48 + map_cells * 4 + 24 if sp and gi else 0
            assert stats['screenProbeAllocatedBytes'] == expected_bytes
            assert 0 <= stats['screenProbeAdaptiveCount'] <= capacity
            epoch = stats['gatherMethodEpoch']
            assert type(epoch) is int and epoch >= 0
            if previous_epoch is not None:
                if mode != previous_mode or tag in ('sp-gi-off', 'sp-gi-on'):
                    assert epoch > previous_epoch, 'mode/GI change must reset epoch'
                elif tag != 'sp-resize':
                    assert epoch == previous_epoch, 'unexpected epoch change'
            assert stats['kajiyaRTDGIStageMask'] == (131071 if rtdgi else 0)
            assert stats['kajiyaRTDGIHistoryValid'] is rtdgi
            assert (stats['kajiyaRTDGIAllocatedTextureBytes'] > 0) if rtdgi else (stats['kajiyaRTDGIAllocatedTextureBytes'] == 0)
            assert accum['enabled'] is record['enabled']
            assert accum['autoReset'] is False and accum['maxFrameCount'] == 1
            assert accum['bypassDictionaryKey'] == name + '.rtdgiFiltered'
            assert accum['resetEpochDictionaryKey'] == name + '.gatherMethodEpoch'
            assert str(accum['overflowMode']).split('.')[-1] == 'Stop', 'must stop at maxFrameCount'
            count, before = stage['accumulatedFrameCount'], stage['accumulatedFrameCountBefore']
            assert type(count) is int and type(before) is int
            assert count == (int(record['enabled']) if not rtdgi else 0), 'first-frame reset/count'
            assert before == (0 if previous_count is None else previous_count), 'Accum instance/history replaced or manually reset'
            previous_epoch, previous_count, previous_mode = epoch, count, mode
    return len(records) * len(STAGES)


def validate_images(images, name, stage, enabled, np):
    dimensions = stage['dimensions']
    expected_outputs = {name + '.color', 'Reconstruct.color', 'Accumulate.output'}
    assert set(images) == expected_outputs, 'missing image outputs'
    for output, pixels in images.items():
        assert pixels.shape == (dimensions[1], dimensions[0], 3), (stage['stage'], output, pixels.shape)
        assert pixels.size > 0 and np.isfinite(pixels).all(), (output, 'empty/nonfinite')
        assert pixels.max() > 0, (output, 'black')
    tag = stage['stage']
    if tag.startswith('sp-') or tag == 'rtdgi':
        np.testing.assert_array_equal(images[name + '.color'], images['Reconstruct.color'])
    # Every transition captures its first frame. GI toggles bump the epoch too;
    # equality proves a stopped history did not silently survive the reset.
    if tag != 'traditional' or not enabled:
        np.testing.assert_array_equal(images['Reconstruct.color'], images['Accumulate.output'])


def capture_file(directory, tag, output):
    files = list(Path(directory).glob(tag + '.' + output + '.*.exr'))
    assert len(files) == 1, (tag, output, 'missing/duplicate capture', files)
    return files[0]


def check(directory):
    directory = Path(directory)
    records = json.loads((directory / 'complete.json').read_text(encoding='utf-8'))
    stage_count = validate_records(records)
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'build/final-gather-python'))
    import numpy as np
    import OpenEXR
    image_count = 0
    for record in records:
        name = 'DDGI' if record['backend'] == 'RTXGIDDGI' else 'WorldCache'
        for stage in record['stages']:
            tag = record['backend'] + ('-on-' if record['enabled'] else '-off-') + stage['stage']
            images = {}
            for output in (name + '.color', 'Reconstruct.color', 'Accumulate.output'):
                path = capture_file(directory, tag, output)
                with OpenEXR.File(str(path)) as image:
                    channels = image.channels()
                    images[output] = (channels['RGBA'].pixels[..., :3] if 'RGBA' in channels else channels['RGB'].pixels).copy()
                image_count += 1
            validate_images(images, name, stage, record['enabled'], np)
    assert image_count == stage_count * 3
    print(f'PASS: {len(records)} runs, {stage_count} stages, {image_count} EXRs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    check(parser.parse_args().directory)
