"""Self-contained local HTML with real measurements, images and fixed-scale maps."""
from pathlib import Path
import json,base64,html,argparse
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
j=json.loads((D/'metrics.json').read_text());c=json.loads((D/'convergence-check.json').read_text());prefix='/onFrameRender/RenderGraphExe::execute()'
def image(name,label):
    b=base64.b64encode((D/name).read_bytes()).decode()
    return f'<figure><figcaption>{label}</figcaption><a href="{name}"><img src="data:image/png;base64,{b}" alt="{label}" loading="lazy"></a></figure>'
rows=[]
for mode,label in [('worldcache','Lumen World Cache + Half FG'),('ddgi','DDGI + Half FG')]:
    m=j['metrics'][mode];t=j['timing'][mode];passname='WorldCache' if mode=='worldcache' else 'DDGI';update='WorldCacheUpdate' if mode=='worldcache' else 'ProbeUpdate'
    rows.append(f'<tr><td>{label}</td><td>{t[prefix+"/gpu_time"]["median_ms"]:.4f}</td><td>{t[prefix+"/"+passname+"/"+update+"/gpu_time"]["median_ms"]:.4f}</td><td>{m["mse"]:.8g}</td><td>{m["global_relative_l2"]:.3%}</td><td>{m["mean_hdr_flip"]:.5f}</td></tr>')
stages=[]
for mode in ['worldcache','ddgi']:
    for k,v in j['timing'][mode].items():
        if k.startswith(prefix) and k.endswith('/gpu_time') and '/raytraceScene/' not in k:
            stages.append(f'<tr><td>{mode}</td><td><code>{html.escape(k[len(prefix):])}</code></td><td>{v["median_ms"]:.4f}</td></tr>')
text='''<title>World Cache 漫反射对比</title><meta name="claude:viewport-fit-sides" content="cover"><style>
/* Measured engineering report: comparison table, shared-exposure images, fixed-scale errors. */
:root{--bg:#f3f6f9;--fg:#20303d;--muted:#536b7b;--line:#b6c9d5;--surface:#fff;--accent:#066e89;--body:Segoe UI,Microsoft YaHei,system-ui,sans-serif;--head:Georgia,serif;--code:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#182630;--fg:#e4edf3;--muted:#afc2cf;--line:#496272;--surface:#223846;--accent:#81d9ee;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#182630;--fg:#e4edf3;--muted:#afc2cf;--line:#496272;--surface:#223846;--accent:#81d9ee;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.8 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px}main{max-width:1440px;margin:auto}h1{font:2.3rem/1.35 var(--head)}h2{margin-top:36px;text-wrap:balance}p,li{max-width:95ch}.table{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid var(--line);padding:10px;text-align:left}th,figcaption{color:var(--muted)}.images{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}.maps{display:grid;grid-template-columns:1fr 1fr;gap:16px}figure{margin:0;min-width:0}img{max-width:100%;display:block}code,pre{font-family:var(--code);overflow-wrap:anywhere}pre{overflow:auto;background:var(--surface);padding:16px;font-size:12px}a{color:var(--accent)}.note{border-left:3px solid var(--accent);padding-left:18px}@media(max-width:800px){.images,.maps{grid-template-columns:1fr}}
</style><main><h1>Lumen World Cache 漫反射对比</h1><p>2026-11-30 · RTX 5070 / D3D12 · SponzaLambert · 1920×1080，两个缓存后端共用 960×540 Half Final Gather。</p>
<p class="note"><strong>结论：</strong>此配置下 World Cache 显著更快；质量指标各有胜负：DDGI 的线性 HDR MSE 更低，World Cache 的 mean HDR-FLIP 更低。不是等更新预算实验，也不是 UE 与 Falcor 的直接性能对比。</p>
<h2>性能与质量</h2><div class="table"><table><thead><tr><th>方案</th><th>完整图 GPU ms ↓</th><th>缓存更新 ms ↓</th><th>线性 HDR MSE ↓</th><th>Global relative L2 ↓</th><th>Mean HDR-FLIP ↓</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></div>
<p>完整图包含 Visibility、缓存/探针更新、主着色、Half FG、重建、Accumulate 和显示。缓存更新仅为 WorldCacheUpdate / ProbeUpdate；不能把嵌套分项重复加到总时间。三批各256帧，剔除每批前4条，取批中位数再取中位数。未锁 GPU 时钟；正式渲染与另一会话基准串行，运行输入哈希无变化。</p>
<h2>统一曝光图像</h2><p>从同一 PT 参考亮度第99百分位选定展示曝光，ACES fitted + sRGB。每张图没有单独提亮。普通显示下差异较小，可打开原生1080p图像检查细节。</p><div class="images">'''+image('reference.png','Path Tracing Reference / 131072 spp')+image('worldcache.png','World Cache + Half FG')+image('ddgi.png','DDGI + Half FG')+'''</div>
<h2>HDR-FLIP 热力图</h2><p>统一 Magma 色表 [0,1]，暗色误差低、浅黄色误差高；mask 外为背景色。HDR-FLIP 扫描参考推导的13次曝光，范围 −3.975 到 +8.530 EV，ACES / PPD67，因此会显著暴露普通展示曝光下很暗区域的差异；不能把0.13解释为13%像素错误。</p><div class="maps">'''+image('worldcache-hdr-flip.png','World Cache / mean 0.13087')+image('ddgi-hdr-flip.png','DDGI / mean 0.28344')+'''</div>
<p>从热力图看，DDGI 两侧暗拱与柱边存在较大范围的感知差异，World Cache 的高误差更集中在细边缘及局部区域。线性MSE对绝对亮度更敏感，最亮10%表面分别贡献 World Cache约65.1%、DDGI约83.1%的平方误差。由此不能推导单一“全面更好”的结论。</p>
<h2>配置与公平性</h2><ul><li>World Cache：目标 UE f914da43；2²⁰条目、首层半径5.12m、分辨率80、downsample8、MaxBounces3（2材质顶点+终跳）、continue .5、history16、age64、view pre-exposure1、cache pre-exposure1/16、ray clamp40。官方Vec2蓝噪声，packed key/R16 state/R11G11B10 lighting/fixed1000累计，单原地Update。</li><li>DDGI：沿用历史Sponza配置24×12×16=4608 probes、256 rays/probe、autoBounds、hysteresis .97、normal/view bias .05，relocation/classification启用。</li><li>共用现有FG/重建：Center GBuffer、Half FG960×540、jitter关闭、仅diffuse；不改Final Gather算法；无WRC、RTXDI、ReSTIR、NRD。8192帧预热，随后32768帧SingleCompensated屏幕累积，缓存持续更新。</li><li>PT：独立PathTracer，无FG/缓存，8spp/帧，31表面/漫反射反弹，NEE+MIS、RR关闭，两条独立65536spp序列平均。</li></ul>
<p>World Cache与DDGI不是相同更新射线预算；该实验回答各自上述配置的成本/质量，不证明等预算优劣。第1/16/64等截图已经经过8192帧缓存预热，仅表示屏幕累积长度，<strong>不是缓存冷启动收敛曲线</strong>。</p>
<h2>收敛与参考限制</h2><p>PT参考噪声估计 MSE=3.735×10⁻⁷，占World Cache误差0.246%、DDGI误差0.635%；参考relative RMS约0.0952%。参考翻倍引起两方案MSE变化分别约−0.256%、−0.681%，通过本轮1%工程门限。但World Cache的HDR-FLIP随参考翻倍变化约1.10%，随累积16384→32768变化约1.23%；故感知指标不宣称已严格收敛到1%。两方案FLIP差距很大，但应保留此参考敏感性说明。</p>
<h2>移植与审核边界</h2><p>完成8个首轮源码调研、1个指标调研及8个全新实现审核；主线程修正并由原审核员窄复核。10项CPU契约测试及实际shader/后端切换回归通过。未运行UE做逐像素/逐毫秒验证。</p><p>对齐判断限定普通点灯、零角度方向灯及opaque Lambert。为与PT/DDGI同场景比较，保留Falcor共享点光radius4与近场衰减；这不是UE光度模型逐值复制。天空角域过滤是明确接口近似；面积灯/spot/finite-angle、IES等不在已验收等价范围。保留官方原地parent读写近似，不再额外加snapshot/独立evict。用户已有WorldRadianceCache修改保留，未提交/推送。</p>
<h2>GPU分项</h2><div class="table"><table><thead><tr><th>方案</th><th>阶段</th><th>ms</th></tr></thead><tbody>'''+''.join(stages)+'''</tbody></table></div>
<h2>指标来源</h2><p><a href="https://arxiv.org/html/2106.12372">NRC 2021</a> 使用相对误差、FLIP和时序稳定性评估；<a href="https://github.com/NVlabs/flip">官方 FLIP / HDR-FLIP</a> 用于本报告感知误差。Global relative L2=√(Σ(X−R)²/ΣR²)，不是逐像素MRSE。门限是本实验工程约定，不是论文通用合格标准。</p><p>原始EXR、GPU captures、参数、源码及DLL哈希存放于同目录及上级manifest/snapshot。<a href="metrics.json">完整指标JSON</a> · <a href="convergence-check.json">收敛诊断</a>。</p><details><summary>收敛诊断原始值</summary><pre>'''+html.escape(json.dumps(c,indent=2))+'''</pre></details></main>'''
(D/'report.html').write_text(text,encoding='utf-8');print(D/'report.html')
