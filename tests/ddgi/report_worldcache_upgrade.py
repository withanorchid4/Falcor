"""Generate a local, self-contained comparison report from measured JSON/PNGs."""
from pathlib import Path
import json,base64,html,argparse
p=argparse.ArgumentParser();p.add_argument('baseline',type=Path);p.add_argument('updated',type=Path);a=p.parse_args()
d=json.loads((a.updated/'comparison.json').read_text())
rows=[];pictures=[]
for scene,s in d['scenes'].items():
    for mode in ['baseline','updated']:
        m=s[mode]['4096'];g=s[mode]['gpu'];prefix='/onFrameRender/RenderGraphExe::execute()'
        rows.append(f'<tr><td>{scene}</td><td>{mode}</td><td>{g[prefix+"/gpu_time"]["median_ms"]:.4f}</td><td>{g[prefix+"/WorldCache/gpu_time"]["median_ms"]:.4f}</td><td>{m["mse"]:.8g}</td><td>{m["relative_rmse"]:.3%}</td><td>{m["mean_luminance_ratio"]:.5f}</td><td>{s[mode]["reference_noise_over_error"]:.2%}</td></tr>')
    ims=[]
    for label,path in [('PT',a.baseline/(scene+'-reference.png')),('Before',a.baseline/(scene+'-final.png')),('After',a.updated/(scene+'-final.png'))]:
        b=base64.b64encode(path.read_bytes()).decode();ims.append(f'<figure><figcaption>{label}</figcaption><img src="data:image/png;base64,{b}" alt="{scene} {label}"></figure>')
    pictures.append('<h2>'+scene+'</h2><div class="images">'+''.join(ims)+'</div>')
page='''<title>World Cache 升级验证</title><meta name="claude:viewport-fit-sides" content="cover"><style>
/* Lab notebook: measured results first, fixed-exposure images second. */
:root{--bg:#f3f6f8;--fg:#182a35;--muted:#546a78;--line:#c5d1d9;--accent:#006f87;--surface:#fff;--heading:Georgia,serif;--body:Segoe UI,system-ui,sans-serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#15212a;--fg:#e5edf2;--muted:#a8bac6;--line:#3c5362;--accent:#7dd3e5;--surface:#1d303c;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#15212a;--fg:#e5edf2;--muted:#a8bac6;--line:#3c5362;--accent:#7dd3e5;--surface:#1d303c;color-scheme:dark}
body{background:var(--bg);color:var(--fg);font:16px/1.65 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px;margin:0}main{max-width:1400px;margin:auto}h1,h2{font-family:var(--heading);text-wrap:balance}h1{font-size:2rem}.table{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;border-bottom:1px solid var(--line);padding:10px}th{color:var(--muted)}.images{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}figure{margin:0;min-width:0}img{max-width:100%;display:block}figcaption{color:var(--muted)}pre{overflow:auto;font:12px/1.6 var(--mono);background:var(--surface);padding:16px}p,li{max-width:90ch}@media(max-width:700px){.images{grid-template-columns:1fr}}
</style><main><h1>Lumen World Cache 升级验证</h1>
<p>RTX 5070 · D3D12 · 960×540 · 半分辨率漫反射 Final Gather。相同静态相机与光照；缓存预热 2048 帧，屏幕累积 4096 帧；无 NRD、RTXDI、ReSTIR。GPU 为三批各128帧的批中位数再取中位数。完整图包含 Visibility、WorldCache、重建、累积和显示；WorldCache 包含更新与 FG，不能将其嵌套分项相加。</p>
<h2>实测结果</h2><div class="table"><table><thead><tr><th>场景</th><th>版本</th><th>Graph GPU ms</th><th>WorldCache ms</th><th>线性 HDR MSE</th><th>相对 RMSE</th><th>平均亮度/PT</th><th>参考噪声/误差</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></div>
<p>误差仅统计共同可见表面。PT 为有限样本参考；两条独立序列平均，噪声估计来自两序列差异。PNG 共用各场景 PT 推导的曝光及 ACES 映射，未分别提亮。重置/移动快照仅为单帧烟测，不用于证明累积质量改善。两个场景不能代表所有动态场景或复杂材质。</p>
<h2>实施与审查</h2><ul><li>完整窗口先查重，再竞争空槽；保留完整坐标键及无自旋发布。</li><li>next-vertex 当前直接光冷启动回传；不重复顶点计数。</li><li>父层历史从只读 lighting 快照继承；淘汰独立 dispatch，消除继承/淘汰竞争。</li><li>查询有效性与 direct-only miss fallback；亮度截断先于 albedo 传播。</li><li>切平面随机过滤保留为可选项，默认关闭；首轮默认开启未改善这两个场景的静态误差。</li><li>8 个独立子 agent 分项审查，主线程修正；关键修正再由原审查 agent 复核。未声称移植 UE 完整材质排序、incoming 副缓存或 RDG 架构。</li></ul>
<p>仍保留原有全场景动态失效策略；本版没有声称已解决持续运动下每帧重置的问题。原有用户 WorldRadianceCache 改动保持，不属于本升级。</p>'''+''.join(pictures)+'<h2>原始统计</h2><pre>'+html.escape(json.dumps(d,ensure_ascii=False,indent=2))+'</pre></main>'
(a.updated/'report.html').write_text(page,encoding='utf-8')
print(a.updated/'report.html')
