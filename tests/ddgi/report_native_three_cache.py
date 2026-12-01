"""Render measured three-cache results as a local HTML experiment report."""
from pathlib import Path
import argparse,json,html
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
j=json.loads((D/'metrics.json').read_text(encoding='utf-8'));verification=json.loads((D/'input-verification.json').read_text())
P='/onFrameRender/RenderGraphExe::execute()';E=P+'/WorldCache/'
methods=[('worldcache','Lumen World Cache','WorldCacheUpdate'),('sharc','SHaRC compact 32位','SHaRCUpdate'),('kajiya','Kajiya 线性SH','KajiyaUpdate')]
def ms(m,key):return m['gpu'][key+'/gpu_time']['median_ms']
def image(name,label):return f'<figure><figcaption>{label}</figcaption><a href="{name}.png"><img src="{name}.png" alt="{label}" loading="lazy"></a></figure>'
rows=[];convergence=[];timing=[]
for key,label,update in methods:
 m=j['methods'][key]
 rows.append(f'<tr><th>{label}</th><td>{ms(m,P):.4f}</td><td>{ms(m,E+update):.4f}</td><td>{ms(m,E+"HalfGather"):.4f}</td><td>{m["mse"]:.7g}</td><td>{m["relative_l2"]:.3%}</td><td>{m["hdr_flip"]:.5f}</td><td>{m["luminance_ratio"]:.5f}</td></tr>')
 passed=abs(m['accumulation_doubling_mse_change'])<.01 and abs(m['accumulation_doubling_flip_change'])<.01
 convergence.append(f'<tr><th>{label}</th><td>{m["accumulation_doubling_mse_change"]:+.3%}</td><td>{m["accumulation_doubling_flip_change"]:+.3%}</td><td>{"通过" if passed else "未通过"}</td></tr>')
 timing.extend(f'<tr><td>{label}</td><td><code>{html.escape(k.removeprefix(P))}</code></td><td>{v["median_ms"]:.5f}</td></tr>' for k,v in m['gpu'].items() if not k.endswith('/raytraceScene/gpu_time'))
page='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>三种光照缓存实验</title><style>
/* Research notebook: definition and measured stages precede cost interpretation. */
:root{--bg:#f3f6f9;--fg:#20323f;--muted:#536b7b;--line:#b6c7d3;--surface:#fff;--accent:#086c85;--body:"Segoe UI","Microsoft YaHei",system-ui,sans-serif;--heading:Georgia,"Microsoft YaHei",serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16242e;--fg:#e4edf4;--muted:#adc2d0;--line:#496272;--surface:#1c2d38;--accent:#7bd4e9;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16242e;--fg:#e4edf4;--muted:#adc2d0;--line:#496272;--surface:#1c2d38;--accent:#7bd4e9;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.85 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:36px}main{max-width:1400px;margin:auto}h1{font:2.3rem/1.4 var(--heading);text-wrap:balance}h2{font-size:1.5rem;margin-top:40px;text-wrap:balance}h3{font-size:1.12rem}p,li{max-width:88ch}a{color:var(--accent)}figcaption,.muted{color:var(--muted)}.scroll{max-width:100%;overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line)}thead th{color:var(--muted)}tbody th{font-weight:500}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}figure{margin:0;min-width:0}img{display:block;width:100%;height:auto}pre{background:var(--surface);padding:18px;overflow:auto;font:14px/1.8 var(--mono)}code{overflow-wrap:anywhere}summary{cursor:pointer}a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:3px}footer{margin-top:35px;font-size:14px}@media(max-width:800px){.images{grid-template-columns:1fr}h1{font-size:1.8rem}td,th{font-size:14px;padding:8px}}
</style></head><body><main><header><p class="muted">2026-12-01 · SponzaLambert · 1920×1080 · RTX 5070 / D3D12</p><h1>Lumen World Cache、SHaRC 与 Kajiya 对比</h1><p>本实验比较三种独立光照缓存更新方法在共同漫反射Final Gather下的性能与画质。Final Gather（FG）从可见表面发射射线，查询命中点附近的缓存来估计间接光。</p></header>
<h2>实验摘要</h2><p>Kajiya相对World Cache将线性HDR MSE降低约19.1%，完整渲染图耗时增加约15.5%。它的HDR-FLIP高约5.0%，因此本轮画质排序随评价指标变化。SHaRC的HDR-FLIP在三者中最低。</p><p>WC与SHaRC的结果复现了上一轮共同FG测试的主要结论。三者分别保留原有空间尺度、容量和训练预算，测得差异包含这些配置与缓存算法的共同作用。</p>
<h2>整体架构与比较范围</h2><pre>共同场景、相机、材质与光源接口
                 ↓
各后端独立生成更新射线、传播光照并维护缓存
    World Cache / SHaRC / Kajiya
                 ↓
共同FG：从可见点A采样射线，命中B后查询缓存
                 ↓
后端适配器返回B的漫反射总出射光
                 ↓
共同半分辨率重建、屏幕累积与PT评价</pre>
<p>本轮没有公共训练路径记录。缓存自行选择更新位置和终止条件；FG的起点、方向采样、A→B几何射线、重建与累积使用共同实现。屏幕端不续追，也不使用SHaRC独有的segment／footprint查询门控。</p>
<h3>缓存返回值与局部光照</h3><p>WC与SHaRC的有效缓存值已经包含表面的总漫反射出射光，所以FG命中后可以直接使用。Kajiya存储方向入射光照的SH系数，适配器按B的法线求值，再计算 <code>局部光(B) + 反照率(B) × 缓存响应(B)</code>。查询中的法线描述表面朝向；Lambert反射出射光不随观察方向变化。</p><p>Kajiya的局部项包含直接光、自发光和面积光NEE。NEE指显式选择光源并做阴影测试；该局部项与训练端对可采样发光三角形的发光抑制规则配套。WC／SHaRC的既有失败保底函数保持不变。本场景只启用方向光，没有面积光或环境光。</p>
<h2>配置与预算</h2><div class="scroll"><table><thead><tr><th>项目</th><th>World Cache</th><th>SHaRC</th><th>Kajiya</th></tr></thead><tbody>
<tr><th>输出／FG</th><td colspan="3">1920×1080／960×540；固定采样相位；纯漫反射；无ReSTIR、NRD、RTXDI或WRC复用</td></tr>
<tr><th>照明</th><td colspan="3">方向光RGB强度50；点光源关闭；环境光关闭</td></tr>
<tr><th>相机</th><td colspan="3">位置(−9,1.6,0)，目标(8,2.5,0)，焦距18，frameHeight 24</td></tr>
<tr><th>更新起点</th><td>8×8屏幕下采样</td><td>5×5相机射线下采样</td><td>缓存条目自身的位置与方向分区</td></tr>
<tr><th>路径与更新设置</th><td>bounces=3，继续概率0.5，历史缓存估计</td><td>最多8顶点，SDK传播与重采样</td><td>16方向分区；每活跃条目16可达性检查、4历史验证候选、4新样本；一次命中递归反馈</td></tr>
<tr><th>容量</th><td>2²⁰槽</td><td>2²²槽，32位compact</td><td>65536条目，12层32³网格</td></tr>
<tr><th>基础格宽</th><td>0.128 m；首次变粗距离5.12 m</td><td>最细0.025 m；sceneScale=20</td><td>0.02 m，每层翻倍，按相机中心网格选层</td></tr>
<tr><th>光照表示</th><td>总出射光，R11G11B10</td><td>总出射光，材质demodulation</td><td>方向reservoir与RGB L1 SH；线性SH求值开启</td></tr>
<tr><th>历史</th><td>history=16</td><td>history=20，stale=60</td><td>reservoir M上限30；SH新结果权重0.25；rank／life维护</td></tr>
<tr><th>诊断</th><td>默认配置</td><td>原有配置</td><td>kajiyaDiagnostics=false</td></tr>
</tbody></table></div>
<p>Kajiya采用官方缓存构建阶段，并使用Messiah式线性SH查询 <code>dot(sh, float4(0.8862, 1.0233*normal))</code>。官方Geomerics非线性选项未在本轮测量。背面着色、可采样发光归属、旧样本随机重放和暂停写入修复均包含在本轮版本中。</p>
<h2>测量方法</h2><ol><li>每个后端预热8192帧，然后清空屏幕历史并累积16384帧。期间缓存持续更新。保存512至16384帧的多档结果，并用8192／16384帧检查累积变化。</li><li>计时前取消法线与位置图的额外导出，预热profiler 32帧，再采集三批各256次renderFrame。每批去掉前4条有效记录并取中位数，最终取批中位数的中位数。GPU事件存在嵌套，不能将整图和子阶段重复相加。</li><li>复用既有65536 spp独立PT参考。三组GBuffer法线均与参考逐位一致；场景和相机参数保持匹配。本轮新增PT计算为0秒。</li><li>画质在共同可见表面mask内计算。MSE为线性HDR RGB平方误差均值；Relative L2为√(Σ误差²/Σ参考²)。HDR-FLIP采用官方评价库、PPD67、ACES与共同参考推导的曝光范围。</li></ol>
<h2>性能与画质结果</h2><div class="scroll"><table><thead><tr><th>方法</th><th>Graph ms ↓</th><th>更新 ms ↓</th><th>Half FG ms ↓</th><th>HDR MSE ↓</th><th>Relative L2 ↓</th><th>HDR-FLIP ↓</th><th>亮度/PT</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></div>
<p>三者平均亮度与PT的差异均小于0.22%。整体亮度接近时，局部高亮、阴影边界和材质区域的误差仍会改变指标。线性MSE更重地惩罚高亮区域的绝对误差；HDR-FLIP包含感知变换与空间比较，所以本轮两项指标给出了不同排序。</p>
<h2>统一曝光图像</h2><p>所有图像使用PT表面亮度第99百分位推导的同一曝光，再经过相同ACES fitted与sRGB变换。点击图片可查看1920×1080原图。</p><div class="images">'''+image('reference','PT Reference · 65536 spp')+''.join(image(k,label) for k,label,_ in methods)+'''</div>
<h2>Kajiya 的 FG 耗时分析</h2><p>Kajiya的Half FG为0.4890 ms，比WC多约0.1820 ms。当前计时只有完整FG事件，没有分离SH算术、材质构建、局部直接光和查询维护，因此差额的来源尚未通过消融测量。</p>
<div class="scroll"><table><thead><tr><th>缓存命中后的工作</th><th>WC／SHaRC</th><th>Kajiya</th></tr></thead><tbody><tr><th>返回光照</th><td>读取缓存总出射光</td><td>读取SH并按B法线求漫反射响应，乘B反照率</td></tr><tr><th>B的局部着色</th><td>总出射光命中通常直接返回；失败时才保底</td><td>命中和失败都计算局部项；方向光通常需要阴影射线</td></tr><tr><th>材质访问</th><td>按查询需求读取；SHaRC需要材质恢复因子</td><td>查询需要法线和反照率；局部函数再次创建材质实例，编译器是否消除重复尚未核实</td></tr><tr><th>查询写入</th><td>各自原有查询行为</td><td>更新开启时执行分配、保活和位置投票</td></tr></tbody></table></div>
<p>当前线性SH每个颜色通道只做一次四维点积。命中缓存后的局部光照与阴影测试包含几何追踪和材质计算，因而是优先核查的耗时来源。这里只给出工作量解释，尚未确定它们分别贡献多少毫秒。</p>
<p>下一轮可以分别测量复用已有材质实例、跳过B的阴影测试、用常量替代SH算术，以及关闭查询维护写入后的FG时间。这些版本只用于耗时诊断，其中改变光照或维护行为的版本不进入正式画质排名。</p>
<h2>累积稳定性与参考限制</h2><div class="scroll"><table><thead><tr><th>方法</th><th>累积翻倍MSE变化</th><th>累积翻倍FLIP变化</th><th>1%门限</th></tr></thead><tbody>'''+''.join(convergence)+'''</tbody></table></div>
<p>三组MSE变化均小于1%，但FLIP变化超过1%，所以16384帧结果未达到本实验约定的严格稳态条件。该门限是工程约定。静态累积品质也没有覆盖灯光变化、相机运动和遮挡变化的响应。</p><p>复用的65536 spp参考包含采样噪声，未完成第二条独立基础参考序列的噪声验证。因此接近参考噪声量级的小差异应标记为精度受限。本轮没有32／64位SHaRC、Kajiya线性／非线性SH或等显存、等更新时间的成对测试。</p>
<h2>运行完整性与复现</h2><p>本轮渲染正常退出，完整运行记录存在。清单内输入结束复验变更列表为 <code>'''+html.escape(str(verification['changed']))+'''</code>。三后端顺序运行，未锁GPU时钟，也未做跨进程重复计时。总渲染协议用时约194.4秒，不包含之后的CPU评分。</p>
<p>Kajiya仍采用固定容量RT发射加活跃判断，当前Falcor没有对应的间接RT接口；稀疏缓存时存在无效线程发射开销。阶段依赖通过Falcor自动资源同步处理，诊断计数在正式计时中关闭。缓存资源和更新预算不同，报告保留各自参数而未强行等量化。</p>
<ul><li><a href="metrics.json">完整指标与GPU批次中位数</a></li><li><a href="complete.json">运行配置、相机与统计</a></li><li><a href="input-verification.json">输入复验结果</a></li><li>相邻目录 <code>native-three-cache-20261201-inputs/</code> 保存输入源码、插件、哈希清单和工作区补丁。</li><li>执行脚本：<code>tests/ddgi/native_three_cache_comparison.py</code>；评分脚本：<code>tests/ddgi/score_native_wc_sharc32.py</code>；本报告生成器：<code>tests/ddgi/report_native_three_cache.py</code>。</li></ul>
<details><summary>完整 GPU 分项表</summary><div class="scroll"><table><thead><tr><th>方法</th><th>事件</th><th>ms</th></tr></thead><tbody>'''+''.join(timing)+'''</tbody></table></div></details><footer class="muted">测量设备：NVIDIA GeForce RTX 5070，驱动621.01。原始EXR与计时JSON保存在本报告目录。</footer></main></body></html>'''
(D/'实验报告.html').write_text(page,encoding='utf-8');print(D/'实验报告.html')
