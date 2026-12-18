"""Matched AO x temporal neighbor reuse comparison. Run ao_visual_capture.py
with AO_VISUAL_PERMUTATIONS=1 and the same jobs.json as the PT reference set.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from build_rtdgi_ao_methods import ROOT, DELTA_COLORS, DELTA_LIMIT, chart, display, font, heat, read

ASSETS = ROOT / 'docs/images/rtdgi-ao-permutations'
Y = np.array([.2126, .7152, .0722], np.float32)
METHODS = ('off', 'on', 'lumen')
STATES = ('reuse', 'center')


def change_panel(job, images, errors):
    """Same scale within and across the two rows. The middle column isolates Lumen AO."""
    w, h, gap = 960, 540, 12
    canvas = Image.new('RGB', (3*w+4*gap, 2*h+270), '#101724')
    draw = ImageDraw.Draw(canvas)
    for col, label in enumerate(('关闭 AO · RTDGI 与 PT 的亮度差', '从关闭 AO 换为 Lumen AO', '从 Kajiya AO 换为 Lumen AO')):
        x = gap + (w+gap)*col
        draw.text((x+w//2, 47), label, font=font(37), fill='#f4f7fa', anchor='mm')
        for row, state in enumerate(STATES):
            y = 93 + row*(h+gap)
            e = errors[state]
            if col == 0:
                # Negative is dark. Match the convention of the other maps
                # by using orange for a deficit in the baseline.
                value = (images['pt'] - images[state]['off']) @ Y
                value[~images['valid']] = 0.
                limit = .1
            else:
                value = e['lumen'] - e['off' if col == 1 else 'on']
                limit = DELTA_LIMIT
            tile = heat(value, DELTA_COLORS, limit, True)
            canvas.paste(tile.resize((w, h), Image.Resampling.LANCZOS), (x, y))
            draw.rounded_rectangle((x+10, y+10, x+326, y+61), radius=6, fill='#101724')
            text = '邻域复用开启' if row == 0 else '邻域复用关闭'
            draw.text((x+168, y+35), text, anchor='mm', font=font(30), fill='white')
        legend = ('比 PT 亮', '比 PT 暗') if col == 0 else ('误差减小', '误差增大')
        strip = heat(np.linspace(0, 1, 420)[None, :], DELTA_COLORS, 1).resize((420, 21))
        canvas.paste(strip, (x+270, 1242))
        for edge, text, anchor in [(x+252, legend[0], 'rm'), (x+708, legend[1], 'lm')]:
            draw.text((edge, 1252), text, font=font(32), fill='white', anchor=anchor)
    canvas.save(ASSETS / (job['id']+'-change.png'))


def analyze(capture, references, job):
    folder = capture / job['id']
    info = read(folder/'complete.json')
    meta = read(references/'pt-complete.json')
    assert meta['withinBudget'] and meta['totalWallSeconds'] <= 300
    for name, sha in meta['sourceHashes'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == sha
    assert info['job'] == job and info['newPTSeconds'] == 0
    assert meta['scene'] == job['scene'] == 'SponzaLambert'
    assert meta['resolution'] == info['resolution'] == [1280, 720]
    assert info['averagedFrames'] == 32 and info['frozenCacheUpdates'] == 4096
    assert info['backend'] == 'LumenWorldCache' and info['hitLighting'] == 'CommonCache'
    assert next(r['camera'] for r in meta['records'] if r['view']==job['id']) == job['camera']
    with np.load(references/(job['id']+'-pt.npz')) as pt, np.load(folder/'geometry.npz') as fg:
        np.testing.assert_array_equal(pt['position'], fg['position'])
        valid = pt['position'][..., 3] > 0
        reference = pt['color']
    records = {r['tag']:r for r in info['records']}
    assert len(records) == 6 and np.isfinite(reference).all()
    direct = None
    images = {'pt': display(reference, job['exposure']), 'valid': valid}
    results, errors, visibility = {}, {}, {}
    for state in STATES:
        rgb, gi, pre = {}, {}, {}
        for method in METHODS:
            tag = state+'-rtdgi-'+method
            p, stats = records[tag]['properties'], records[tag]['stats']
            assert p['finalGatherMode'] == 'KajiyaRTDGI' and p['gatherLightingMode'] == 'CommonCache'
            assert not p['updateEnabled'] and stats['worldCacheUpdates'] == 4096
            assert stats['kajiyaRTDGIFrame'] == 544
            assert p['kajiyaRTDGITemporalPermutations'] == stats['kajiyaRTDGITemporalPermutations'] == (state=='reuse')
            assert p['kajiyaRTDGIAO'] == (method!='off')
            assert p['kajiyaRTDGIAOMethod'] == ('Lumen' if method=='lumen' else 'Kajiya')
            with np.load(folder/(tag+'.npz')) as frame:
                rgb[method], gi[method], pre[method] = frame['color'], frame['indirect'], frame['preComposite']
                if method=='lumen':
                    visibility[state] = frame['ao']
                    assert 0 <= visibility[state].min() < .8 and visibility[state].max() <= 1.
            if direct is None:
                direct = rgb[method]-gi[method]
            np.testing.assert_allclose(rgb[method]-gi[method], direct, atol=2e-5, rtol=1e-5)
            assert np.isfinite(rgb[method]).all()
        np.testing.assert_array_equal(pre['lumen'], pre['off'])
        images[state] = {m:display(rgb[m],job['exposure']) for m in METHODS}
        e = {m:np.abs(images[state][m]-images['pt']).mean(axis=-1) for m in METHODS}
        errors[state] = e
        for error in e.values():
            error[~valid] = 0.
        # Restrict the physical brightness comparison to surfaces with no primary direct light.
        shadow = valid & (np.abs(direct).max(axis=-1) < 1e-5)
        contact = shadow & (visibility[state] < .8)
        results[state] = {}
        for key, mask in [('visible',valid), ('shadow',shadow), ('occludedShadow',contact)]:
            assert mask.any()
            base = (images[state]['off']-images['pt']) @ Y
            stats = {
                'pixels':int(mask.sum()),
                'displayMAE':{m:float(e[m][mask].mean()) for m in METHODS},
                'linearMAE':{m:float(np.abs(rgb[m]-reference)[mask].mean()) for m in METHODS},
                'signedDisplayError':{m:float(((images[state][m]-images['pt']) @ Y)[mask].mean()) for m in METHODS},
                'deltaLumenVsNative':float((e['lumen']-e['on'])[mask].mean()),
                'deltaLumenVsOff':float((e['lumen']-e['off'])[mask].mean()),
                'baseDarkerShare':float((base[mask]<-.01).mean()),
            }
            if key!='visible':
                refY = (reference @ Y)[mask].mean()
                stats['indirectOverPT'] = {m:float((gi[m] @ Y)[mask].mean()/refY) for m in METHODS}
            for side, subset in [('dark',mask & (base<-.01)),('bright',mask & (base>.01))]:
                if subset.any():
                    stats[side+'DeltaVsOff'] = float((e['lumen']-e['off'])[subset].mean())
            results[state][key] = stats
        # Diagnostic only: match the mean linear luminance of the AO-off baseline
        # in unlit pixels, applying ONE shared gain to all three GI images.
        # Do not change any of the displayed captures or primary error metrics.
        gain = float((reference @ Y)[shadow].mean() / (gi['off'] @ Y)[shadow].mean())
        normalized = {m: display(gi[m]*gain,job['exposure']) for m in METHODS}
        results[state]['matchedBaseline'] = {
            'gain':gain,
            'shadowMAE':{m:float(np.abs(normalized[m]-images['pt'])[shadow].mean()) for m in METHODS},
            'occludedShadowMAE':{m:float(np.abs(normalized[m]-images['pt'])[contact].mean()) for m in METHODS},
        }
    np.testing.assert_array_equal(visibility['center'], visibility['reuse'])
    for crop in (False,True):
        chart(job, {'rtdgi-on':images['center']['on'],'pt':images['pt'],'rtdgi-lumen':images['center']['lumen']},
              {'rtdgi-on':errors['center']['on'],'rtdgi-lumen':errors['center']['lumen']},crop=crop,assets=ASSETS)
    change_panel(job, images, errors)
    (folder/'analysis.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path)
    parser.add_argument('references',type=Path)
    args = parser.parse_args()
    ASSETS.mkdir(exist_ok=True,parents=True)
    for job in read(args.capture/'jobs.json'):
        analyze(args.capture,args.references,job)
