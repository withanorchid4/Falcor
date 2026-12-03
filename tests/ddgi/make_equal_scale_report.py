"""Generate a local, data-driven equal-scale GI report (CPU only).

Usage: python -I tests/ddgi/make_equal_scale_report.py [--root PATH]
Missing measurements remain explicitly unmeasured. No scoring or GPU work runs here.
"""
import argparse
import html
import json
import math
from pathlib import Path
import shutil
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / 'build/equal-scale-gi-20261202'
SELECTED = REPO / 'tests/ddgi/equal_scale_selected_config.json'
METHODS = [('worldcache', 'Lumen World Cache'), ('sharc', 'SHaRC 32位'),
           ('kajiya', 'Kajiya 线性SH'), ('amdgi12', 'AMD GI-1.2')]
SCENES = [('sponza', 'Sponza'), ('emerald', '翡翠广场')]
UPDATES = dict(worldcache='WorldCacheUpdate', sharc='SHaRCUpdate',
               kajiya='KajiyaUpdate', amdgi12='AmdGI12Update')
MISSING = '未测'


def esc(value):
    return html.escape(str(value), quote=True)


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def number(value, precision=4, factor=1, suffix=''):
    return f'{value * factor:.{precision}f}{suffix}' if finite(value) else MISSING


def cell(value):
    if value is None:
        return MISSING
    return esc(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)


def table(headers, rows):
    return '<div class="scroll"><table><thead><tr>' + ''.join(
        '<th scope="col">' + esc(x) + '</th>' for x in headers
    ) + '</tr></thead><tbody>' + ''.join(
        '<tr>' + ''.join('<td>' + str(x) + '</td>' for x in row) + '</tr>' for row in rows
    ) + '</tbody></table></div>'


def scope(timing, suffix):
    matches = [v for k, v in timing.items() if k.endswith('/' + suffix + '/gpu_time') and isinstance(v, dict)]
    return matches[0] if len(matches) == 1 else {}


def event_ms(events, name):
    matches = [e.get('ms') for e in events if e.get('name') == name]
    return matches[0] if len(matches) == 1 else None


def response_status(data):
    status = data.get('t90_status', data.get('status'))
    limited = data.get('measurement_precision_limited')
    if limited:
        return '噪声受限（' + esc(status or 'noise-limited') + '）'
    labels = {'measured': '实测', 'endpoint-unqualified': '稳态端点未通过',
              'noise-limited': '噪声受限', 'censored': '观测期内未达到门限'}
    return esc(labels.get(status, status)) if status is not None else MISSING


def response_t90(data):
    # Only the qualified raw result is eligible; diagnostics never fill a blank.
    status = data.get('t90_status', data.get('status'))
    if status == 'measured' and not data.get('measurement_precision_limited'):
        return number(data.get('t90_frames'), 0)
    return '未取得有效值' if data else MISSING


STYLE = '''<style>
/* A measurement notebook pairs quality images with source-backed numeric tables. */
:root{--bg:#ffffff;--fg:#191919;--muted:#626b75;--line:#d4dce4;--accent:#1757ac;--surface:#f1f5f9;--heading:"Segoe UI","Microsoft YaHei",sans-serif;--body:"Microsoft YaHei","Segoe UI",sans-serif;--mono:Consolas,monospace;color-scheme:light}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#191919;--fg:#efefef;--muted:#acb7c4;--line:#46515d;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#191919;--fg:#efefef;--muted:#acb7c4;--line:#46515d;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.9 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px}main{max-width:1320px;margin:auto;min-width:0}h1,h2,h3,h4{font-family:var(--heading);text-wrap:balance}h1{font-size:2rem;line-height:1.4}h2{font-size:1.5rem}h3{font-size:1.2rem}p{max-width:85ch}section{display:grid;gap:16px;margin-block:36px;min-width:0}section>*{margin-block:0}.muted,figcaption{color:var(--muted)}.scroll{overflow-x:auto;max-width:100%;min-width:0}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:10px 12px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}th{color:var(--muted);font-weight:600}code,pre{font-family:var(--mono)}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:var(--accent)}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}figure{margin:0;min-width:0}img{display:block;width:100%;height:auto;max-width:100%}figcaption{font-size:14px}.legend{max-width:650px}details{padding:16px;background:var(--surface);min-width:0}summary{cursor:pointer}a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:4px}@media(max-width:720px){.images{grid-template-columns:1fr}h1{font-size:1.65rem}th,td{padding:8px;font-size:14px}}
</style>'''


class Report:
    def __init__(self, root, out, selected):
        self.root = Path(root).resolve()
        self.out = Path(out).resolve()
        self.selected = Path(selected).resolve()
        self.sources = []
        self.issues = []

    def load(self, path):
        path = Path(path)
        try:
            value = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(value, dict):
                raise ValueError('JSON 顶层必须是对象')
        except (OSError, ValueError) as error:
            self.sources.append((path, '未测／不可读取'))
            if path.exists():
                self.issues.append(f'{path}: {error}')
            return {}
        self.sources.append((path, '已读取'))
        return value

    def image(self, scene, filename, caption, legend=False):
        if not isinstance(filename, str):
            return '<p class="muted">' + esc(caption) + '：未测</p>'
        base = (self.root / 'static' / scene).resolve()
        source = (base / filename).resolve()
        # Metrics may name nested files, but may not escape the static scene folder.
        if not source.is_relative_to(base) or source.suffix.lower() != '.png' or not source.is_file():
            return '<p class="muted">' + esc(caption) + '：图像未提供</p>'
        dest = self.out / 'assets' / scene / source.relative_to(base)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source != dest.resolve():
            shutil.copy2(source, dest)
        url = quote(dest.relative_to(self.out).as_posix(), safe='/')
        image = f'<img src="{esc(url)}" alt="{esc(caption)}" loading="lazy"' + (' class="legend"' if legend else '') + '>'
        return f'<figure><a href="{esc(url)}" target="_blank" rel="noopener" aria-label="放大查看：{esc(caption)}">{image}</a><figcaption>{esc(caption)}</figcaption></figure>'

    def response(self, selected):
        rounds = {scene: [] for scene, _ in SCENES}
        content = ['<section><h2>灯光变化与更新预算</h2>',
                   '<p>响应实验把方向光强度从 50 降到 25，并保留光照缓存及其历史。变化前后各运行 4096 帧，旧稳态和新稳态分别取 64 帧均值。每个响应窗口包含 4 帧。误差降到旧新稳态差值的 10% 后，要求连续三个窗口通过门限，再将第一个合格窗口的末帧记为 T90，也就是完成 90% 区域光照变化的测量帧数。4 帧窗口带来至多 3 帧的时间平滑，连续确认增加 8 帧观测延迟。</p>',
                   '<p>首轮逐像素测量遇到了噪声限制，因此对同一批响应图像进行空间池化，并选择 64×64 像素的块光照指标来校准预算。每块至少包含 50% 可见表面像素，先在表面像素上求 RGB 均值，再对有效块的响应误差求均方根。块光照 T90 描述较大区域平均光照的变化速度；逐像素误差及其噪声状态另表保留。</p>',
                   '<p>噪声底使用晚期 4 帧窗口与新稳态 64 帧均值的误差估计。原始误差与稳态端点通过检查后才记录有效 T90。噪声校正结果属于诊断量，表中不将它用于补齐有效 T90。</p>',
                   '<p>更新预算最多调整两次。下表依次展示初始预算、第一次调整和第二次调整的测量。最终预算及其有效响应测量在跨轮汇总表中对应列出。</p>']
        for index, title in enumerate(('初始预算', '第一次预算调整', '第二次预算调整')):
            content.append('<h3>' + title + '</h3>')
            for scene, label in SCENES:
                base = self.root / f'calibration{index}' / scene
                block = self.load(base / 'block-response-64.json')
                pixel = self.load(base / 'response-metrics.json')
                runs = pixel.get('runs') or []
                run = runs[0] if runs and isinstance(runs[0], dict) else {}
                rounds[scene].append((index, block, run.get('config', {}).get('budgets', {})))
                content.append('<h4>' + label + '</h4>')
                content.append('<p>本轮更新预算：' + cell(run.get('config', {}).get('budgets')) + '。</p>')
                rows = []
                for method, name in METHODS:
                    d = block.get('methods', {}).get(method, {})
                    rows.append([esc(name), response_t90(d), response_status(d),
                                 number(d.get('matched_4_vs_64_noise_normalized', d.get('floor'))),
                                 number(d.get('late_64_vs_64_rmse'), 6),
                                 cell(d.get('confirmation_windows')), cell(d.get('observation_end_frame'))])
                content.append(table(['方法', '块光照 T90 帧', '状态', '归一化噪声底',
                                      '新稳态端点漂移 RMSE', '连续确认窗口数', '观测截止帧'], rows))
                valid = [d.get('t90_frames') for d in block.get('methods', {}).values()
                         if isinstance(d, dict) and d.get('t90_status', d.get('status')) == 'measured'
                         and not d.get('measurement_precision_limited') and finite(d.get('t90_frames'))]
                if len(valid) == len(METHODS) and min(valid) > 0:
                    content.append('<p>四种方法的有效块光照 T90 最大值／最小值为 ' + number(max(valid) / min(valid), 3) + '。预算接近程度以这个实测比值核查。</p>')
                else:
                    content.append('<p>本轮未包含四种方法的完整有效测量。最终配置的响应测量在下方按更新预算跨轮汇总。</p>')
                content.append('<details><summary>逐像素响应与噪声状态</summary>' + table(
                    ['方法', '逐像素 T90 帧', '状态', '归一化噪声底'],
                    [[esc(name), response_t90(run.get('methods', {}).get(method, {})),
                      response_status(run.get('methods', {}).get(method, {})),
                      number(run.get('methods', {}).get(method, {}).get('matched_4_vs_64_noise_normalized'))]
                     for method, name in METHODS]) + '</details>')
                windows = []
                for method, name in METHODS:
                    for w in block.get('methods', {}).get(method, {}).get('windows', []):
                        windows.append([esc(name), cell(w.get('start_frame')), cell(w.get('end_frame')),
                                        number(w.get('normalized_rmse')), number(w.get('rmse'), 6)])
                content.append('<details><summary>块光照原始响应窗口</summary>' + (
                    table(['方法', '起始帧', '结束帧', '归一化误差', 'RMSE'], windows)
                    if windows else '<p>未测</p>') + '</details>')
        content.append('<h3>最终预算的跨轮响应汇总</h3><p>每种方法按最终配置中的更新参数匹配各轮预算，然后选取相同预算下最新的有效块光照 T90。表中注明测量轮次；未重跑的方法可以沿用较早轮次。</p>')
        budget_keys = dict(worldcache='worldCacheDownsample', sharc='sharcUpdateDownsample',
                           kajiya='kajiyaUpdateStride', amdgi12='amdGI12UpdateStride')
        for scene, label in SCENES:
            rows, values = [], []
            for method, name in METHODS:
                key = budget_keys[method]
                target = selected.get('properties', {}).get(scene, {}).get(method, {}).get(key)
                chosen = None
                for index, block, budgets in reversed(rounds[scene]):
                    d = block.get('methods', {}).get(method, {})
                    if (target is not None and budgets.get(key) == target
                            and d.get('t90_status', d.get('status')) == 'measured'
                            and not d.get('measurement_precision_limited')
                            and finite(d.get('t90_frames')) and d['t90_frames'] > 0):
                        chosen = (index, d)
                        break
                if chosen is None:
                    rows.append([esc(name), esc(key), cell(target), MISSING, MISSING, '未取得对应预算的有效测量'])
                else:
                    index, d = chosen
                    values.append(d['t90_frames'])
                    rows.append([esc(name), esc(key), cell(target), f'calibration{index}', response_t90(d), response_status(d)])
            content.append('<h4>' + label + '</h4>' + table(
                ['方法', '更新参数', '最终预算', '测量来源', '块光照 T90 帧', '状态'], rows))
            if len(values) == len(METHODS):
                content.append('<p>最终预算对应的有效块光照 T90 最大值／最小值为 ' + number(max(values) / min(values), 3) + '。该比值记录实际响应差距。</p>')
            else:
                content.append('<p>最终预算尚缺有效响应测量，响应速度匹配状态为未确认。</p>')
        return ''.join(content) + '</section>'

    def scene(self, scene, label, nsight):
        data = self.load(self.root / 'static' / scene / 'scene-metrics.json')
        ns = nsight.get(scene, {})
        accumulation = data.get('accumulation')
        content = [f'<section id="{scene}"><h2>{label}静态质量与性能</h2>',
                   '<p>静态结果采用选定预算，方向光强度为 50。' + ('每种方法预热 8192 帧后累积 16384 帧。' if data else '正式静态测量未完成。') + '</p>']
        captures = {}
        for method, _ in METHODS:
            captures[method] = data.get('methods', {}).get(method, {}).get('captures', {})
        quality, performance = [], []
        for method, name in METHODS:
            full = captures[method].get(str(accumulation), {})
            single = captures[method].get('single', {})
            timing = data.get('timing', {}).get(method, {})
            graph = scope(timing, 'RenderGraphExe::execute()')
            graph_ms = graph.get('median_ms')
            trace_ms = event_ms(ns.get(method, {}).get('events', []), 'RenderGraphExe::execute()')
            difference = (trace_ms / graph_ms - 1) * 100 if finite(graph_ms) and graph_ms > 0 and finite(trace_ms) else None
            quality.append([esc(name), number(full.get('mse_linear_hdr'), 6),
                            number(full.get('relative_l2'), 3, 100, '%'), number(full.get('hdr_flip_mean')),
                            number(full.get('mean_luminance_ratio'), 5),
                            number(single.get('mse_linear_hdr'), 6), number(single.get('hdr_flip_mean'))])
            performance.append([esc(name), number(graph_ms), number(trace_ms), number(difference, 1, suffix='%'),
                                number(scope(timing, UPDATES[method]).get('median_ms')),
                                number(scope(timing, 'PrimaryShading').get('median_ms')),
                                ('不适用' if method == 'amdgi12' else number(scope(timing, 'HalfGather').get('median_ms'))),
                                number(graph.get('min_batch_median_ms')) + '–' + number(graph.get('max_batch_median_ms'))])
        content.append(table(['方法', '累积 HDR MSE ↓', 'Relative L2 ↓', 'HDR-FLIP ↓', '亮度/PT',
                              '单帧 HDR MSE', '单帧 HDR-FLIP'], quality))
        content.append('<h3>双重 GPU 计时</h3>' + table(
            ['方法', 'Falcor Graph ms', 'Nsight Graph ms', '捕获差异', '更新 ms', '主表面着色 ms',
             '半分辨率 Final Gather ms', 'Falcor 批中位数范围 ms'], performance))
        content.append('<p>Falcor 多帧计时作为运行基准，Nsight 单帧捕获提供阶段和硬件指标。捕获差异按 Nsight／Falcor − 1 计算。AMD 更新区间包含屏幕探针滤波、投影和最终插值，所以它覆盖的成像工作多于单独计时的半分辨率 Final Gather 路径。嵌套阶段不能直接相加。</p>')
        content.append('<h3>Nsight 阶段瓶颈</h3><p>下表按捕获耗时列出每种方法的主要细分阶段。SM 和 VRAM 吞吐分别表示计算单元和显存相对于各自峰值持续吞吐的利用率；L2 命中率表示请求命中二级缓存的比例。</p>')
        for method, name in METHODS:
            trace = ns.get(method, {})
            events = trace.get('events', [])
            candidates = [e for e in events if finite(e.get('ms')) and
                          (e.get('indent', 0) >= 32 or e.get('name') in ('PrimaryShading', 'HalfGather'))
                          and e.get('name') not in ('raytraceScene', 'PrefixSum::execute', *UPDATES.values())]
            if method == 'kajiya':
                candidates += [e for e in events if e.get('name') == 'KajiyaUpdate' and finite(e.get('ms'))]
            rows = []
            for event in sorted(candidates, key=lambda e: e['ms'], reverse=True)[:5]:
                scopes = [s for s in trace.get('hardware_scopes', [])
                          if s.get('path', '').endswith('/' + event['name'])]
                metrics = scopes[0] if len(scopes) == 1 else {}
                rows.append([esc(event['name']), number(event['ms']), *[
                    number(metrics.get(key), 1, suffix='%') for key in
                    ('sm_throughput_pct', 'vram_throughput_pct', 'l2_hit_pct')]])
            content.append('<h4>' + esc(name) + '</h4>' + (
                table(['阶段', 'Nsight ms', 'SM 峰值吞吐', 'VRAM 峰值吞吐', 'L2 命中'], rows)
                if rows else '<p>未测，阶段瓶颈尚未取得捕获数据。</p>'))
        content.append('<h3>统一曝光原图</h3><p>展示图沿用静态评分输出的曝光。曝光由对应 PT 可见表面亮度第 99 百分位推导，然后应用 ACES 与 sRGB 变换。点击图像可打开原尺寸文件。</p><div class="images">')
        content.append(self.image(scene, 'pt-final.png', label + ' PT 参考'))
        for method, name in METHODS:
            full = captures[method].get(str(accumulation), {})
            content.append(self.image(scene, full.get('outputs', {}).get('image'), name + ' · 累积帧数 ' + str(accumulation if accumulation is not None else MISSING)))
        content.append('</div>')
        for key, title, legend, description in (
            ('hdr_flip', 'HDR-FLIP 误差热图', 'legend-hdr-flip.png',
             'HDR-FLIP 衡量显示后的感知差异，固定 Magma 色表范围为 0 至 1。黑紫表示低误差，橙黄表示高误差，深灰区域没有可见表面。'),
            ('linear_hdr_rmse', '线性 HDR 误差热图', 'legend-linear-hdr-rmse.png',
             '逐像素 RGB 均方根误差除以 PT 表面亮度第 99 百分位后，使用范围 0 至 0.1 的 Magma 色表。超过色阶的误差显示为浅黄色，评分保留未截断数值。')):
            content.append('<h3>' + title + '</h3><p>' + description + '</p>')
            content.append(self.image(scene, legend, title + '色阶', True) + '<div class="images">')
            for method, name in METHODS:
                full = captures[method].get(str(accumulation), {})
                caption = name
                if key == 'linear_hdr_rmse':
                    caption += ' · 超出色阶的表面像素 ' + number(full.get('linear_hdr_rmse_fraction_above_scale'), 3, 100, '%')
                content.append(self.image(scene, full.get('outputs', {}).get(key), caption))
            content.append('</div>')
        content.append('<details><summary>预热后单帧原图</summary><div class="images">')
        for method, name in METHODS:
            content.append(self.image(scene, captures[method].get('single', {}).get('outputs', {}).get('image'), name + ' · 无屏幕累积'))
        content.append('</div></details>')
        metadata = {'accumulation': accumulation, 'reference': data.get('reference'),
                    'complete_config': data.get('complete', {}).get('config'),
                    'scoring_metadata': {k: v for k, v in data.items() if k not in ('methods', 'timing', 'complete')}}
        content.append('<details><summary>静态评分与参考元数据</summary><pre>' + esc(json.dumps(metadata, ensure_ascii=False, indent=2)) + '</pre></details></section>')
        return ''.join(content)

    def summary(self):
        data=self.load(self.root/'discussion.json')
        paragraphs=data.get('paragraphs',[])
        return ('<section><h2>实验结果</h2>'+''.join('<p>'+esc(p)+'</p>' for p in paragraphs)+'</section>') if paragraphs else ''

    def build(self):
        self.out.mkdir(parents=True, exist_ok=True)
        selected = self.load(self.selected)
        nsight = self.load(self.root / 'nsight/all-scenes-summary.json')
        content = ['<header><p class="muted">同空间尺度 · 静态质量 · 灯光响应 · 双重 GPU 计时</p><h1>同空间尺度全局光照对比</h1>',
                   '<p>本实验比较 Lumen World Cache、SHaRC、Kajiya 和 AMD GI-1.2 在相同空间格宽及接近的光照恢复速度下的质量与 GPU 成本。两个场景均为 1920×1080，使用漫反射材质和唯一方向光，关闭点光源及环境照明。</p></header>',
                   self.summary(),
                   '<section><h2>空间尺度与光照表示</h2>',
                   '<p>四种方法统一采用 0.128 m 的最小空间格宽，并按到相机的欧氏距离选择空间层级。首层半径统一为 1.792 m；这个范围为 Kajiya 的 32³ 网格保留了覆盖安全余量。格宽和层级统一后，各方法继续使用自身的方向信息、表面信息和光照更新流程。</p>',
                   '<p>AMD GI-1.2 把表面位置投影到二维空间记录，因此它的二维投影键与三维空间缓存键保留了不同的表面分组方式。统一格宽后，方向和表面表示的差异也会反映在质量及性能测量中。</p>',
                   table(['方法', '保留的光照表示', '成像路径'], [
                       ['Lumen World Cache', '表面出射光缓存', '半分辨率 Final Gather'],
                       ['SHaRC 32位', 'SDK 紧凑键及去除材质因子的缓存值', '半分辨率 Final Gather'],
                       ['Kajiya 线性SH', '32³ 层级网格、方向样本及一阶球谐表示', '半分辨率 Final Gather'],
                       ['AMD GI-1.2', '二维表面投影、方向探针及多级光照单元', '原生全分辨率球谐插值']]),
                   '<p>Final Gather 从相机可见表面发射射线，再查询命中点的缓存光照。半分辨率采样结果会重建到最终图像分辨率。各方法的缓存历史在响应实验中持续保留，预算校准只调整更新预算。</p>',
                   '<h3>最终选择配置</h3><p>配置状态：' + ('已读取，完整参数如下。' if selected else '未提供。') + '</p>',
                   '<pre>' + esc(json.dumps(selected, ensure_ascii=False, indent=2)) + '</pre></section>',
                   self.response(selected)]
        for scene, label in SCENES:
            content.append(self.scene(scene, label, nsight))
        for scene,label in SCENES:
            spatial=self.load(self.root/'static'/scene/'spatial-audit.json')
            if spatial:
                content.append('<section><h2>'+label+'空间尺度核验</h2><p>在同一组相机可见表面位置上按共同规则计算层级，实际缓存键请求另行诊断。下列分位数描述这个共同位置集合的空间尺度。</p><pre>'+esc(json.dumps(spatial,ensure_ascii=False,indent=2))+'</pre></section>')
        content.append('<section><h2>测量流程与 PT 参考</h2><p>静态实验的预热帧数和累积帧数以最终配置及评分元数据为准。Falcor 基准使用多批 GPU 时间戳记录；批次和帧数在运行配置中保存。Nsight 对每个场景的各算法单独捕获一帧，并保留阶段标记。时钟状态、缓存状态和工具跟踪会使捕获耗时偏离多帧基准。</p><p>本轮复用 Sponza 65536 spp 和翡翠广场 11216 spp 的路径追踪（PT）参考，新增 PT 计算为 0 秒。spp 表示每像素样本数。参考文件、随机种子和已有时间记录保存在静态评分元数据中；两份参考均没有第二条独立随机序列的噪声测量。</p></section>')
        diagnostics=self.load(self.root/'diagnostic-summary.json')
        if diagnostics:
            content.append('<section><h2>空间请求与更新工作量</h2><p>诊断另行运行，原子计数和同步读取不参与正式计时。层级直方图按实际缓存键请求计数；不同方法的请求来源不同，因此绝对请求数分别列出。</p><pre>'+esc(json.dumps(diagnostics,ensure_ascii=False,indent=2))+'</pre></section>')
        content.append('<section><h2>数据文件</h2><p>响应结果读取 calibration0 至 calibration2 下的场景文件。静态图像和热图只从 static 下的对应场景复制，性能捕获读取 nsight/all-scenes-summary.json。诊断目录不参与有效结果选择。</p>' + table(
            ['文件', '读取状态'], [[esc(p), esc(status)] for p, status in self.sources]))
        if self.issues:
            content.append('<h3>文件读取问题</h3><ul>' + ''.join('<li>' + esc(x) + '</li>' for x in self.issues) + '</ul>')
        content.append('</section>')
        document = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>同空间尺度光照对比</title>' + STYLE + '</head><body><main>' + ''.join(content) + '</main></body></html>'
        path = self.out / 'report.html'
        path.write_text(document, encoding='utf-8')
        return path


def build(root=ROOT, out=None, selected=SELECTED):
    return Report(root, out if out is not None else Path(root) / 'report', selected).build()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, help='Default: ROOT/report')
    parser.add_argument('--selected-config', type=Path, default=SELECTED)
    args = parser.parse_args()
    print(build(args.root, args.out, args.selected_config))


if __name__ == '__main__':
    main()
