"""Report matched WRC A/B images and timings; baseline difference is not accuracy."""
from pathlib import Path
import argparse
import json
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build/final-gather-python'))
sys.path.append(str(ROOT / 'build/convergence-python'))
import numpy as np
import OpenEXR
import flip_evaluator
from PIL import Image, ImageDraw, ImageFont


def read(path):
    a = OpenEXR.File(str(path)).channels()['RGB'].pixels
    assert np.isfinite(a).all(), path
    return a.astype(np.float32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/wrc-persistent-comparison')
    args = parser.parse_args()
    out = args.output
    summary = {'scenes': {}}
    font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 22)
    page = ['<!doctype html><meta charset="utf-8"><title>WRC 跨帧缓存 A/B</title>',
            '<style>body{font:16px/1.7 system-ui;max-width:1450px;margin:30px auto;padding:20px}img{max-width:100%}table{border-collapse:collapse}td,th{padding:8px 14px;border:1px solid #ddd}pre{white-space:pre-wrap}</style>',
            '<h1>WRC 跨帧维护 · A/B/B/A</h1>',
            '<p>RTX 5070，D3D12 Release，1920×1080。只切换 wrcPersistentCache；原路径 wrcMaxAge=0，新路径按 key 分散过期。前 32 次探针更新保持逐帧着色。缓存键、法线处理、材质、屏幕缓存、半分辨率重建、采样预算均相同。</p>',
            '<p>每个场景按 A/B/B/A 独立启动；相同预热和采样序列。512 帧计时去掉前 4 条记录，取两次窗口均值，并保留窗口间波动。计时不包含截图或诊断回读。首轮 A/B 在计时后重置屏幕累积，保存 1024/2048 帧结果。原始帧仅作为噪声/相关性观察，4 帧方差不能当作无偏质量指标。</p>']
    for scene in ['sponza', 'emerald']:
        runs = sorted(p for p in out.glob(scene + '-*') if p.is_dir() and (p / 'complete.json').exists())
        if len(runs) != 4:
            continue
        data = {p.name: json.loads((p / 'complete.json').read_text()) for p in runs}
        props = [d['properties'].copy() for d in data.values()]
        for p in props:
            p.pop('wrcPersistentCache')
        assert all(p == props[0] for p in props), 'Unexpected A/B property difference'
        gpu = {}
        for run in runs:
            events = json.loads((run / 'timing.json').read_text())['events']
            gpu[run.name] = {k: statistics.mean(v['records'][4:]) for k, v in events.items()
                             if k.endswith('/gpu_time') and len(v['records']) > 4}
        prefix = '/onFrameRender/RenderGraphExe::execute()'
        stage_paths = {'Graph': prefix, 'ProbeUpdate': prefix + '/DDGI/ProbeUpdate'}
        stage_paths.update({s: prefix + '/DDGI/ProbeUpdate/' + s for s in
                           ['WRCMaintain', 'WRCTrace', 'WRCBuild', 'WRCPrepare', 'WRCShade', 'WRCGather', 'SDKUpdate']})
        stats_keys = ['wrcValidRays', 'wrcShadedEntries', 'wrcTemporalReusedEntries', 'wrcRetainedEntries',
                      'wrcExpiredEntries', 'wrcResidentEntries', 'wrcFallbackRays', 'wrcProbeLimitFailures',
                      'wrcProbeSteps', 'wrcShadeEvaluations', 'fgGatherHits', 'fgScreenCacheHits', 'fgWrcHits', 'fgShadedHits']
        modes = {}
        for mode in ['baseline', 'persistent']:
            selected = [p for p in runs if p.name.endswith(mode)]
            modes[mode] = {
                'gpu_ms': {s: statistics.mean(gpu[p.name].get(path + '/gpu_time', 0) for p in selected) for s, path in stage_paths.items()},
                'gpu_windows_ms': {s: [gpu[p.name].get(path + '/gpu_time', 0) for p in selected] for s, path in stage_paths.items()},
                'counters': {k: statistics.mean(x[k] for p in selected for x in data[p.name]['snapshots']) for k in stats_keys}}
        a_dir, b_dir = out / (scene + '-0-baseline'), out / (scene + '-1-persistent')
        total = data[a_dir.name]['case']['qualityFrames']
        image_path = lambda d, i: next(d.glob(str(i) + '.Accumulate.output.*.exr'))
        a, b = read(image_path(a_dir, total)), read(image_path(b_dir, total))
        na = read(next(a_dir.glob(str(total) + '.Visibility.normW.*.exr')))
        nb = read(next(b_dir.glob(str(total) + '.Visibility.normW.*.exr')))
        assert np.array_equal(na, nb), 'GBuffer A/B mismatch'
        mask = (na * na).sum(-1) > .5
        weights = np.array([.2126, .7152, .0722])
        la, lb = a @ weights, b @ weights
        quality = {'relative_rgb_rmse_percent': float(100 * np.sqrt(np.mean((b[mask].astype(float) - a[mask]) ** 2) / np.mean(a[mask].astype(float) ** 2))),
                   'mean_luminance_change_percent': float(100 * (lb[mask].mean() / la[mask].mean() - 1))}
        _, _, params = flip_evaluator.evaluate(a, a, 'HDR', applyMagma=False, parameters={'ppd': 67, 'tonemapper': 'ACES'})
        quality['ab_hdr_flip'] = float(flip_evaluator.evaluate(a, b, 'HDR', applyMagma=False, parameters=params.copy())[0][:, :, 0][mask].mean())
        trimmed = mask & (la <= np.quantile(la[mask], .99)) & (lb <= np.quantile(lb[mask], .99))
        quality['ab_rms_excluding_brightest_one_percent'] = float(100 * np.sqrt(np.mean((b[trimmed].astype(float) - a[trimmed]) ** 2) / np.mean(a[trimmed].astype(float) ** 2)))
        for mode, d, im in [('baseline', a_dir, a), ('persistent', b_dir, b)]:
            earlier = read(image_path(d, total // 2))
            le = earlier @ weights
            stable_mask = mask & (le <= np.quantile(le[mask], .99)) & ((im @ weights) <= np.quantile((im @ weights)[mask], .99))
            quality[mode + '_half_to_full_trimmed_rms_percent'] = float(100 * np.sqrt(np.mean((im[stable_mask].astype(float) - earlier[stable_mask]) ** 2) / np.mean(im[stable_mask].astype(float) ** 2)))
            quality[mode + '_half_to_full_rms_percent'] = float(100 * np.sqrt(np.mean((im[mask].astype(float) - earlier[mask]) ** 2) / np.mean(im[mask].astype(float) ** 2)))
            raw = np.stack([read(next(d.glob(f'raw-{i}.DDGI.indirect.*.exr'))) for i in range(4)])
            quality[mode + '_four_frame_indirect_variance'] = float(raw[:, mask].astype(float).var(axis=0).mean())
        # Reuse PT only when the archived reference's geometry/camera normals match exactly.
        reference = ROOT / 'build/sponza-sun50-20261120/pt-8192.Accumulate.output.0.exr'
        ref_norm = ROOT / 'build/sponza-sharc-official-20261122/pt-512.Visibility.normW.0.exr'
        if scene == 'sponza' and reference.exists() and ref_norm.exists() and np.array_equal(read(ref_norm), na):
            ref = read(reference)
            lr = ref @ weights
            dark = mask & (lr < .05)
            _, _, ref_params = flip_evaluator.evaluate(ref, ref, 'HDR', applyMagma=False, parameters={'ppd': 67, 'tonemapper': 'ACES'})
            quality['pt_reference'] = str(reference)
            quality['pt_spp'] = 65536
            for mode, im in [('baseline', a), ('persistent', b)]:
                quality[mode + '_pt_hdr_flip'] = float(flip_evaluator.evaluate(ref, im, 'HDR', applyMagma=False, parameters=ref_params.copy())[0][:, :, 0][mask].mean())
                quality[mode + '_pt_mse'] = float(np.mean((im[mask].astype(float) - ref[mask]) ** 2))
                quality[mode + '_dark_bias_percent'] = float(100 * ((im @ weights)[dark].sum() / lr[dark].sum() - 1))
        exposure = 1 / max(float(np.quantile(la[mask], .99)), 1e-6)
        def display(im, extra_ev=0):
            x = np.maximum(im * exposure * 2 ** extra_ev, 0)
            x = np.clip(x * (2.51 * x + .03) / (x * (2.43 * x + .59) + .14), 0, 1)
            return np.clip(np.where(x <= .0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - .055) * 255 + .5, 0, 255).astype(np.uint8)
        da, db = display(a), display(b)
        diff = np.clip(np.abs(da.astype(float) - db) * 8, 0, 255).astype(np.uint8)
        panel = Image.new('RGB', (1920, 400), (22, 24, 28))
        draw = ImageDraw.Draw(panel)
        for i, (im, label) in enumerate([(da, 'Baseline'), (db, 'Persistent WRC'), (diff, 'Display difference x8')]):
            panel.paste(Image.fromarray(im).resize((640, 360)), (640 * i, 40))
            draw.text((640 * i + 10, 7), scene + ' / ' + label, font=font, fill='white')
        panel.save(out / (scene + '-comparison.png'))
        Image.fromarray(da).save(out / (scene + '-baseline.png'))
        Image.fromarray(db).save(out / (scene + '-persistent.png'))
        crop = (440, 640, 1140, 1080) if scene == 'sponza' else (400, 500, 1100, 940)
        closeup = Image.new('RGB', (1400, 480), (22, 24, 28))
        draw_crop = ImageDraw.Draw(closeup)
        for i, (im, label) in enumerate([(a, 'Baseline +2 EV'), (b, 'Persistent +2 EV')]):
            closeup.paste(Image.fromarray(display(im, 2)).crop(crop), (i * 700, 40))
            draw_crop.text((i * 700 + 10, 7), label, font=font, fill='white')
        closeup.save(out / (scene + '-detail.png'))
        summary['scenes'][scene] = {'modes': modes, 'quality': quality, 'properties': props[0]}
        page += [f'<h2>{scene}</h2><table><tr><th>GPU 阶段</th><th>旧模式 ms</th><th>跨帧模式 ms</th><th>变化</th></tr>']
        for stage in stage_paths:
            v0, v1 = modes['baseline']['gpu_ms'][stage], modes['persistent']['gpu_ms'][stage]
            change = f'{100 * (v1 / v0 - 1):+.2f}%' if v0 else '新增阶段'
            page.append(f'<tr><td>{stage}</td><td>{v0:.4f}</td><td>{v1:.4f}</td><td>{change}</td></tr>')
        page += ['</table>', f'<img src="{scene}-comparison.png"><p>局部同曝光 +2 EV：</p><img src="{scene}-detail.png">', '<h3>图像指标</h3><pre>' + json.dumps(quality, indent=2) + '</pre>']
        if max(quality['baseline_half_to_full_rms_percent'], quality['persistent_half_to_full_rms_percent']) > 5:
            page.append('<p><strong>该场景尚未收敛：</strong>1024→2048 帧的线性 HDR RMS 变化较大，两种模式都有高亮噪声。这里仅报告相同采样序列与相同预算下的 A/B 差异，不能据此断言画质无损或准确性提高。</p>')
        print(scene, json.dumps({'gpu': {m: modes[m]['gpu_ms'] for m in modes}, 'quality': quality}, indent=2), flush=True)
    assert summary['scenes'], 'No completed A/B/B/A scenes'
    page += ['<h2>解释边界</h2><p>A/B 差异不是质量误差。只有相机/法线逐像素一致时才复用已有 Sponza PT 参考；城市只报告前后变化，不宣称更接近真值。截图为固定预算累积，不能排除剩余蒙特卡洛噪声。功能验证涵盖相机移动、光照变化与失效，但本报告的画质/性能为静态场景，不代表动态拖影或移动物体表现。</p>',
             '<p>新模式保持现有 key 编码，并验证已有完整单元坐标以防跨帧回绕误命中；保持逐射线距离和溢出重新着色回退。有限寿命按探针更新次数计算，不按墙钟时间；未复制 DOOM 的分摊老化周期选项。界面单元显示在新模式下仅显示本次新着色条目。</p>',
             '<p><a href="summary.json">完整指标</a> · <a href="run.json">版本、参数和运行清单</a></p>']
    conclusions = []
    for scene, result in summary['scenes'].items():
        v0 = result['modes']['baseline']['gpu_ms']['Graph']
        v1 = result['modes']['persistent']['gpu_ms']['Graph']
        conclusions.append(f'{scene}: {v0:.3f} → {v1:.3f} ms ({100 * (v1 / v0 - 1):+.2f}%)')
    page.insert(4, '<p><strong>本轮结果：</strong>' + '；'.join(conclusions) + '。代表点着色减少，但维护和查询成本抵消了收益；开关保持默认关闭。</p>')
    (out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    (out / 'report.html').write_text('\n'.join(page), encoding='utf-8')


if __name__ == '__main__':
    main()
