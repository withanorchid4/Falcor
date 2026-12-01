"""Generate local HTML report for the independent production backend experiment."""
from pathlib import Path
import json,html,argparse
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
j=json.loads((D/'metrics.json').read_text());P='/onFrameRender/RenderGraphExe::execute()';E=P+'/WorldCache/'
w=j['methods']['worldcache'];s=j['methods']['sharc']
def ms(m,k):return m['gpu'][k+'/gpu_time']['median_ms']
def img(name,label):return f'<figure><figcaption>{label}</figcaption><a href="{name}.png"><img src="{name}.png" alt="{label}" loading="lazy"></a></figure>'
quality=''
for label,m in [('Lumen World Cache',w),('SHaRC compact 32位',s)]:
 quality+=f'<tr><th scope="row">{label}</th><td>{m["mse"]:.7g}</td><td>{m["relative_l2"]:.3%}</td><td>{m["hdr_flip"]:.5f}</td><td>{m["luminance_ratio"]:.5f}</td><td>{ms(m,P):.4f}</td></tr>'
timing=''
for label,wk,sk in [('完整渲染图',P,P),('缓存更新（含融合）',E+'WorldCacheUpdate',E+'SHaRCUpdate'),('主表面着色',E+'PrimaryShading',E+'PrimaryShading'),('半分辨率FG',E+'HalfGather',E+'HalfGather')]:
 timing+=f'<tr><th scope="row">{label}</th><td>{ms(w,wk):.4f}</td><td>{ms(s,sk):.4f}</td><td>{ms(s,sk)-ms(w,wk):+.4f}</td></tr>'
convergence=''.join(f'<tr><th scope="row">{label}</th><td>{m["accumulation_doubling_mse_change"]:+.3%}</td><td>{m["accumulation_doubling_flip_change"]:+.3%}</td><td>未通过</td></tr>' for label,m in [('World Cache',w),('SHaRC compact',s)])
raw=''.join(f'<tr><td>{mode}</td><td><code>{html.escape(k)}</code></td><td>{v["median_ms"]:.5f}</td></tr>' for mode,m in j['methods'].items() for k,v in m['gpu'].items() if not k.endswith('/raytraceScene/gpu_time'))
page='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>原生缓存对比实验</title><style>
/* Measurement notebook: experiment definition, results, then interpretation. */
:root{--bg:#f3f6f9;--fg:#20323f;--muted:#536b7b;--line:#b6c7d3;--surface:#fff;--accent:#086c85;--body:"Segoe UI","Microsoft YaHei",system-ui,sans-serif;--heading:Georgia,"Microsoft YaHei",serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16242e;--fg:#e4edf4;--muted:#adc2d0;--line:#496272;--surface:#1c2d38;--accent:#7bd4e9;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16242e;--fg:#e4edf4;--muted:#adc2d0;--line:#496272;--surface:#1c2d38;--accent:#7bd4e9;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.85 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:36px}main{max-width:1350px;margin:auto}h1{font:2.3rem/1.4 var(--heading);text-wrap:balance}h2{margin-top:42px;font-size:1.5rem;text-wrap:balance}h3{font-size:1.12rem}p,li{max-width:88ch}a{color:var(--accent)}.muted,figcaption{color:var(--muted)}.scroll{max-width:100%;overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid var(--line);padding:10px;text-align:left}thead th{color:var(--muted)}tbody th{font-weight:500}.images{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}figure{margin:0;min-width:0}img{display:block;width:100%;height:auto}pre{background:var(--surface);padding:18px;overflow:auto;font:14px/1.8 var(--mono)}code{overflow-wrap:anywhere}summary{cursor:pointer}a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:3px}.lead{font-size:1.1rem}.scope{background:var(--surface);padding:18px}footer{margin-top:36px;font-size:14px}@media(max-width:800px){.images{grid-template-columns:1fr}h1{font-size:1.8rem}td,th{padding:8px;font-size:14px}}
</style></head><body><main>
<header><p class="muted">2026-12-01 · SponzaLambert · 1920×1080 · RTX 5070 / D3D12</p><h1>Lumen World Cache 与 32 位 SHaRC 原生后端对比</h1><p class="lead">本实验测量项目中两个独立缓存后端的静态画质和GPU耗时。SHaRC启用SDK原生32位compact模式，并保留各自的训练路径、空间尺度、容量与查询策略。</p></header>
<h2>实验摘要</h2>
<p>SHaRC compact相对World Cache将线性HDR MSE降低了20.4%，HDR-FLIP降低了8.3%。完成这一配置的渲染需要额外0.392 ms，约占World Cache完整图耗时的21.3%。其中半分辨率FG增加约0.280 ms，占总差额约七成。</p>
<p>这次测量保留了生产后端的更新预算和空间设置。SHaRC使用四倍槽数、更密的训练起点以及更长的路径上限；这些设置与缓存算法一起影响图像和耗时。因此，这组结果描述的是原有配置下整条渲染路径的表现。</p>
<h2>实验对象与公共流程</h2>
<p>“原生后端”指本项目中的独立Falcor移植实现。World Cache使用对齐UE官方布局的更新代码，SHaRC通过NVIDIA SDK管理缓存。本轮直接运行两个后端，没有将它们接到公共三顶点路径记录上。</p>
<pre aria-label="独立后端实验流程">同一 SponzaLambert 场景、相机与方向光50
    ↓
同一 GBuffer、Lambert 材质与主表面法线修正
    ↓
选择一个独立后端
    ├─ World Cache：原生路径生成 → 分阶段光照计算 → 缓存更新
    └─ SHaRC compact：独立相机路径 → SDK传播与重采样 → 历史融合
    ↓
主表面直接光 + 半分辨率 FG（调用所选后端的查询策略）
    ↓
共同的深度/法线引导重建 → 屏幕累积 → 统一曝光显示
    ↓
与已有的独立 65536 spp PT 图像比较</pre>
<p>Final Gather（FG）从相机可见表面采样漫反射方向，并追踪射线来估计间接光。半分辨率FG在960×540位置上采样，再重建为1920×1080。两组使用相同的起始像素规则和重建通道。</p>
<h3>缓存查询后的路径</h3>
<p>以可见点A发出的射线命中B为例，B的缓存值包含该表面的漫反射出射光。World Cache查询失败时返回B的直接光和自发光，然后结束这条FG路径。该局部项经A反射后就构成A的一跳间接光。</p>
<p>SHaRC的续追会增加FG的实际路径长度。它先检查入射射线段长度、射线覆盖范围和SDK缓存有效性；查询未被接受时，着色器会累加当前点的直接光与自发光，再采样下一段漫反射射线。循环按原有八顶点路径预算执行，并包含低贡献终止及俄罗斯轮盘。</p>
<h2>配置与变量</h2>
<div class="scroll"><table><thead><tr><th>项目</th><th>World Cache</th><th>SHaRC compact</th></tr></thead><tbody>
<tr><th>公共场景与照明</th><td colspan="2">SponzaLambert；方向光RGB强度50；点光源关闭；无环境光</td></tr>
<tr><th>相机</th><td colspan="2">位置(−9, 1.6, 0)，目标(8, 2.5, 0)，焦距18，frameHeight 24</td></tr>
<tr><th>输出与FG</th><td colspan="2">1920×1080；FG 960×540；固定半分辨率起点；无镜面FG、ReSTIR、NRD、RTXDI或WRC复用</td></tr>
<tr><th>每帧训练起点</th><td>8×8下采样，240×135</td><td>5×5下采样，384×216</td></tr>
<tr><th>训练路径设置</th><td>worldCacheBounces=3；继续概率0.5；原生末端缓存查询</td><td>最多8个顶点；SDK重采样可提前结束</td></tr>
<tr><th>空间尺度</th><td>最细格宽0.128 m；首次变粗距离5.12 m</td><td>sceneScale=20，levelBias=2；最细格宽0.025 m，首次变粗距离1 m</td></tr>
<tr><th>表容量</th><td>2²⁰槽</td><td>2²²槽</td></tr>
<tr><th>历史参数</th><td>history=16</td><td>history=20，stale=60</td></tr>
<tr><th>输入光照截断</th><td>原生默认40</td><td>保留原有路径处理</td></tr>
<tr><th>键与法线分桶</th><td>32位键；6个主轴方向桶</td><td>SDK原生32位compact键；8个法线八分区</td></tr>
<tr><th>材质归一化</th><td>直接存储漫反射出射光</td><td>开启material demodulation：缓存时去除材质因子，查询时恢复</td></tr>
<tr><th>持久缓存逻辑容量</th><td>约26 MiB</td><td>144 MiB：hash 16 + accumulation 64 + resolved 64</td></tr>
</tbody></table></div>
<p>SHaRC的compact模式将每个hash槽从8字节改为4字节，累加和历史光照缓冲区大小保持不变。按本轮2²²槽计算，持久缓存从64位模式的160 MiB降到144 MiB。这个数值按缓冲区结构计算，不包含场景、加速结构、路径暂存、屏幕纹理和分配对齐。</p>
<p>空间格子的差别会改变同一位置上共享光照记录的表面范围。SHaRC当前参数只移动距离分界，其格宽按0.025、0.05、0.1 m逐级翻倍。本轮保留这个设置，所以格宽、容量和更新预算都进入了最终测量。</p>
<h2>测量方法</h2>
<ol><li>每个后端先预热8192帧，再清空屏幕累积，并连续累积16384帧；缓存始终继续更新。保存512、1024、2048、4096、8192和16384帧图像。</li>
<li>画质使用线性HDR RGB计算，并采用PT可见表面的共同mask。MSE为RGB平方误差均值；Relative L2为√(Σ误差²/Σ参考²)。HDR-FLIP使用官方评价库、PPD=67、ACES和同一参考推导的曝光参数。</li>
<li>计时前取消位置与法线图像的额外导出，预热profiler 32帧，再采集三批各256次renderFrame。每批去掉前4条有效记录并取中位数，最终取三个批中位数的中位数。GPU分项含嵌套事件，所以分项不重复相加。</li>
<li>PT参考复用同场景、照明和相机的65536 spp图像，本轮新增PT计算为0秒。两组GBuffer法线与参考逐位一致，相机参数相同。</li></ol>
<h2>画质与完整图性能</h2>
<div class="scroll"><table><thead><tr><th>方法</th><th>HDR MSE ↓</th><th>Relative L2 ↓</th><th>HDR-FLIP ↓</th><th>亮度/PT</th><th>Graph ms ↓</th></tr></thead><tbody>'''+quality+'''</tbody></table></div>
<p>平均亮度与PT的差异均小于0.03%，所以本轮主要残差来自局部光照分布，而非整幅图统一偏亮或偏暗。SHaRC在MSE与HDR-FLIP上的改善共同反映了这组配置下更接近参考的图像；这些贡献包括空间格宽、训练供给、历史估计以及FG续追。</p>
<h2>统一曝光图像</h2><p>三图共用PT表面亮度第99百分位推导的曝光，再经过相同的ACES fitted曲线与sRGB变换。点击图片可查看原生分辨率。</p><div class="images">'''+img('reference','PT Reference · 65536 spp')+img('worldcache','Lumen World Cache + Half FG')+img('sharc','SHaRC compact 32位 + Half FG')+'''</div>
<h2>GPU耗时分解</h2><div class="scroll"><table><thead><tr><th>阶段</th><th>WC ms</th><th>SHaRC ms</th><th>SHaRC − WC ms</th></tr></thead><tbody>'''+timing+'''</tbody></table></div>
<p>半分辨率FG贡献了约0.280 ms的额外耗时。SHaRC查询失败后的续追会执行新的几何求交和表面直接光计算，因此这一阶段包含超出首次A→B射线的工作。本轮没有记录额外射线总数，无法把0.280 ms进一步拆成续追、查询和着色三部分。</p>
<p>缓存更新也贡献了约0.110 ms。SHaRC每帧训练起点数是World Cache的2.56倍，路径上限和待扫描表容量也更大，所以更新分项包含不同工作量。完整图差额描述这些阶段合计后的成本。</p>
<h2>累积稳定性与参考精度</h2><div class="scroll"><table><thead><tr><th>方法</th><th>8192→16384帧 MSE变化</th><th>HDR-FLIP变化</th><th>1%稳态门限</th></tr></thead><tbody>'''+convergence+'''</tbody></table></div>
<p>本实验沿用的稳态门限要求MSE和HDR-FLIP在采样翻倍后的变化绝对值都小于1%。当前FLIP变化超过门限，因此16384帧结果标记为尚未满足严格稳态条件。表中记录的是该固定累积预算下的品质。</p>
<p>65536 spp参考自身含采样噪声。此前32768→65536 spp检查中，受控实验两方法评分的MSE与FLIP变化均小于1%；基础参考没有完成第二条独立序列的噪声验证。本轮沿用该参考并披露这项精度限制。</p>
<h2>验证与复现资料</h2><ul>
<li>32位SHaRC运行统计确认compact=true、4194304槽、最多8个顶点；末次SDK查询525952次，命中525493次，sharcNonFinite=0。这些查询计数不包含在资格门控之前被排除的全部候选点。</li>
<li>两组导出的HDR图像均为有限值。World Cache默认未开启缓存诊断计数，因此其零查询/命中统计标记为未采集。</li>
<li>运行正常退出；归档输入清单结束复验变更列表为空。计时在同一GPU上顺序执行；没有锁定时钟，也没有跨进程重复样本。</li>
<li>本轮测量覆盖一个静态视角，未采集灯光阶跃、相机运动或32/64位SHaRC等参数对照。</li></ul>
<p><a href="metrics.json">完整指标</a> · <a href="complete.json">运行配置与统计</a> · <a href="input-verification.json">输入复验</a>。输入归档位于相邻的native-wc-sharc32-20261201-inputs目录。复现脚本为<code>tests/ddgi/native_wc_sharc32_comparison.py</code>与<code>tests/ddgi/score_native_wc_sharc32.py</code>。</p>
<details><summary>完整GPU分项</summary><div class="scroll"><table><thead><tr><th>方法</th><th>事件</th><th>ms</th></tr></thead><tbody>'''+raw+'''</tbody></table></div></details>
<footer class="muted">硬件：NVIDIA GeForce RTX 5070，驱动621.01。测量数据与原始EXR保存在本报告目录。</footer>
</main></body></html>'''
(D/'实验报告.html').write_text(page,encoding='utf-8');print(D/'实验报告.html')
