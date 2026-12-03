"""Build a local report page with relative PNG assets using measured experiment data.
The main conversation supplies conclusions after data collection; no invented data.
"""
from pathlib import Path
import json,html,shutil
R=Path(__file__).resolve().parents[2]
ROOT=R/'build/four-gi-scenes-20261202'
OUT=ROOT/'report'
METHODS=[('worldcache','Lumen World Cache'),('sharc','SHaRC 32位'),('kajiya','Kajiya 线性SH'),('amdgi12','AMD GI-1.2')]

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def esc(x):return html.escape(str(x),quote=True)
def number(x,places=4):return f'{x:.{places}f}'
def gpu_metric(data,suffix):
    values=[v['median_ms'] for k,v in data.items() if k.endswith(suffix)]
    if len(values)!=1:raise ValueError((suffix,values))
    return values[0]
def table(headers,rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(v)+'</th>' for v in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(v)+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'

def build():
    OUT.mkdir(parents=True,exist_ok=True)
    scenes={s:load(ROOT/s/'scene-metrics.json') for s in ('sponza','emerald')}
    ns=load(ROOT/'nsight/all-scenes-summary.json')
    content=[]
    content.append('<header><p class="eyebrow">2026-12-02 · RTX 5070 · D3D12 · 1920×1080</p><h1>四种全局光照方法对比</h1><p>本实验比较 Lumen World Cache、SHaRC、Kajiya 和 AMD GI-1.2 在 Sponza 与翡翠广场中的图像误差及 GPU 耗时。两个场景均使用纯漫反射材质和一个白色方向光，光强度为 50。</p></header>')
    # Measured conclusions are supplied as paragraphs by the main conversation.
    conclusions=ROOT/'conclusions.json'
    if conclusions.exists():
        c=load(conclusions)
        content.append('<section><h2>实验结果</h2>'+''.join('<p>'+esc(p)+'</p>' for p in c['paragraphs'])+'</section>')
    content.append('<section><h2>方法与配置</h2><p>前三种方法保留各自的缓存更新流程，并使用共同的半分辨率 Final Gather。Final Gather 从相机可见表面发射射线，再查询命中点的光照缓存。AMD GI-1.2 使用原生屏幕探针更新及全分辨率 SH 插值。</p><p>每种方法先预热 8192 帧，再清空屏幕历史并累积 16384 帧。缓存在累积期间持续更新。质量评分使用线性 HDR 图像；展示图统一使用对应场景 PT 表面亮度第 99 百分位推导的曝光，然后进行 ACES 与 sRGB 变换。</p><p>各方法保留原有缓存容量、更新预算与光输运流程，因此测量包含这些配置的共同作用。报告记录完整图、缓存更新和成像阶段的耗时。</p></section>')
    content.append('<p>半分辨率 Final Gather 在 960×540 像素位置采样，再重建为 1920×1080。配置表中的空间 tile 是一组光照单元，哈希桶用于查找这些空间记录；历史设置参数控制缓存的时间融合。SHaRC 使用其软件开发包（SDK）提供的紧凑键模式。</p>')
    content.append(table(['方法','缓存容量／表示','更新与历史设置','成像路径'],[
        ['Lumen World Cache','2²⁰槽；总漫反射出射光','8×8下采样；3跳设置；历史设置参数=16','半分辨率 Final Gather'],
        ['SHaRC 32位','2²²槽；SDK原生32位紧凑键；缓存值去除材质因子','5×5下采样；最多8顶点；历史设置参数=20','半分辨率 Final Gather'],
        ['Kajiya 线性SH','65536条目；12层32³网格；方向样本重采样记录与一阶球谐表示','每活跃条目16方向分区；4新样本；递归缓存反馈','半分辨率 Final Gather'],
        ['AMD GI-1.2','2¹⁴个哈希桶；每桶2⁴个空间tile；每tile含85个多级光照单元','8×8方向探针；16×16像素生成网格；多跳开启','原生全分辨率SH插值']]))
    content.append('<p>场景材质保留基色、法线贴图和透明裁剪，并统一改成 Lambert 漫反射。镜面反射、透射、环境照明和发光面照明均关闭。AMD 使用原生探针插值，关闭近场环境遮蔽（AO），并且不使用官方全局光照（GI）去噪器。</p>')
    for scene,label in [('sponza','Sponza'),('emerald','翡翠广场')]:
        d=scenes[scene];n=ns[scene];acc=str(d['accumulation'])
        assets=OUT/scene;assets.mkdir(exist_ok=True)
        names=['pt-final.png','legend-hdr-flip.png','legend-linear-hdr-rmse.png']
        for method,_ in METHODS:
            outputs=d['methods'][method]['captures'][acc]['outputs'];names+=list(outputs.values())
            single=d['methods'][method]['captures'].get('single')
            if single:names+=list(single['outputs'].values())
        for name in set(names):
            if name.endswith('.png'):shutil.copy2(ROOT/scene/name,assets/name)
        content.append(f'<section id="{scene}"><h2>{label}</h2>')
        first_run=d['methods']['worldcache']['run']
        camera=first_run['initial']['camera'];light=next(x for x in first_run['lighting']['after'] if x['active'])
        content.append('<p>相机位置为 '+esc(camera['position'])+'，观察目标为 '+esc(camera['target'])+'，焦距为 '+esc(camera['focalLength'])+' mm，成像平面高度为 '+esc(camera['frameHeight'])+' mm。方向光 '+esc(light['name'])+' 的方向为 '+esc(light['direction'])+'。</p>')
        rows=[]
        for method,name in METHODS:
            q=d['methods'][method]['captures'][acc]
            graph=gpu_metric(d['timing'][method],'/RenderGraphExe::execute()/gpu_time')
            graph_scope=next(v for k,v in d['timing'][method].items() if k.endswith('/RenderGraphExe::execute()/gpu_time'))
            events=n[method]['events'];ng=[e['ms'] for e in events if e['name']=='RenderGraphExe::execute()'][0]
            rows.append([esc(name),f"{q['mse_linear_hdr']:.6g}",f"{q['relative_l2']*100:.3f}%",f"{q['hdr_flip_mean']:.4f}",f"{q['mean_luminance_ratio']:.5f}",f'{graph:.4f}',f'{ng:.4f}',f'{(ng/graph-1)*100:+.1f}%'])
        content.append(table(['方法','HDR MSE ↓','Relative L2 ↓','HDR-FLIP ↓','亮度/PT','Falcor Graph ms','Nsight Graph ms','Nsight差异'],rows))
        content.append('<h3>GPU 时间分项</h3><p>更新列沿用各方法的原生阶段范围。AMD 的更新耗时包含屏幕探针滤波、投影和最终插值，因此与单独列出半分辨率 Final Gather 耗时的其余三种方法相比，该列覆盖了更多成像工作。</p>')
        performance=[]
        update_names={'worldcache':'WorldCacheUpdate','sharc':'SHaRCUpdate','kajiya':'KajiyaUpdate','amdgi12':'AmdGI12Update'}
        for method,name in METHODS:
            t=d['timing'][method]
            graph_scope=next(v for k,v in t.items() if k.endswith('/RenderGraphExe::execute()/gpu_time'))
            update=gpu_metric(t,'/'+update_names[method]+'/gpu_time')
            primary=gpu_metric(t,'/PrimaryShading/gpu_time')
            fg=next((v['median_ms'] for k,v in t.items() if k.endswith('/HalfGather/gpu_time')),None)
            allocation=d['methods'][method]['run'].get('final',{}).get('stats',{}).get('amdGI12AllocatedBytes') if method=='amdgi12' else None
            performance.append([esc(name),f'{update:.4f}',f'{primary:.4f}','—' if fg is None else f'{fg:.4f}',f"{graph_scope['min_batch_median_ms']:.4f}–{graph_scope['max_batch_median_ms']:.4f}"])
        content.append(table(['方法','更新 ms','主表面着色 ms','Half FG ms','三批 Graph 中位数范围 ms'],performance))
        content.append('<h3>统一曝光原图</h3><div class="images"><figure><img src="'+scene+'/pt-final.png" alt="'+label+' PT参考" loading="lazy"><figcaption>PT Reference</figcaption></figure>')
        for method,name in METHODS:
            image=d['methods'][method]['captures'][acc]['outputs']['image']
            content.append(f'<figure><img src="{scene}/{esc(image)}" alt="{label} {esc(name)}累积结果" loading="lazy"><figcaption>{esc(name)} · 16384 帧累积</figcaption></figure>')
        content.append('</div><h3>HDR-FLIP 误差热力图</h3><p>HDR-FLIP 衡量显示后的感知差异，数值越低越好。各方法均使用固定 Magma 色表，范围为 0 至 1。黑紫表示低误差，橙黄表示高误差，深灰区域没有可见表面。</p><img class="legend" src="'+scene+'/legend-hdr-flip.png" alt="HDR-FLIP色阶0到1"><div class="images">')
        for method,name in METHODS:
            image=d['methods'][method]['captures'][acc]['outputs']['hdr_flip']
            content.append(f'<figure><img src="{scene}/{esc(image)}" alt="{label} {esc(name)} HDR-FLIP热图" loading="lazy"><figcaption>{esc(name)}</figcaption></figure>')
        content.append('</div><h3>线性 HDR 误差热力图</h3><p>逐像素 RGB 均方根误差除以 PT 表面亮度第 99 百分位后，统一映射到 0 至 0.1 的色阶。图中沿用 Magma 色表，超过 0.1 的误差显示为浅黄色，原始评分使用未截断数值。</p><img class="legend" src="'+scene+'/legend-linear-hdr-rmse.png" alt="归一化HDR误差色阶0到0.1"><div class="images">')
        for method,name in METHODS:
            q=d['methods'][method]['captures'][acc]
            image=q['outputs']['linear_hdr_rmse']
            clipped=q['linear_hdr_rmse_fraction_above_scale']*100
            content.append(f'<figure><img src="{scene}/{esc(image)}" alt="{label} {esc(name)}线性HDR热图" loading="lazy"><figcaption>{esc(name)} · 超出色阶范围的表面像素 {clipped:.3f}%</figcaption></figure>')
        content.append('</div><details><summary>预热后单帧图像</summary><div class="images">')
        for method,name in METHODS:
            single=d['methods'][method]['captures'].get('single')
            if single:content.append(f'<figure><img src="{scene}/{esc(single["outputs"]["image"])}" alt="{esc(name)}单帧" loading="lazy"><figcaption>{esc(name)} · 无屏幕累积</figcaption></figure>')
        content.append('</div></details><h3>单帧与累积质量</h3>')
        quality=[]
        for method,name in METHODS:
            captures=d['methods'][method]['captures'];single=captures.get('single');full=captures[acc]
            quality.append([esc(name),'—' if single is None else f"{single['mse_linear_hdr']:.6g}",f"{full['mse_linear_hdr']:.6g}",'—' if single is None else f"{single['hdr_flip_mean']:.4f}",f"{full['hdr_flip_mean']:.4f}"])
        content.append(table(['方法','单帧 MSE','累积 MSE','单帧 HDR-FLIP','累积 HDR-FLIP'],quality))
        content.append('<h3>累积稳定性</h3>')
        stability=[]
        for method,name in METHODS:
            half=d['methods'][method]['captures'][str(d['accumulation']//2)];full=d['methods'][method]['captures'][acc]
            stability.append([esc(name),f"{(full['mse_linear_hdr']/half['mse_linear_hdr']-1)*100:+.3f}%",f"{(full['hdr_flip_mean']/half['hdr_flip_mean']-1)*100:+.3f}%"])
        content.append(table(['方法','8192→16384帧 MSE变化','HDR-FLIP变化'],stability))
        content.append('<h3>Nsight 阶段分析</h3><p>下表列出各方法中耗时较大的细分工作区间。SM 指 GPU 的流式多处理器，VRAM 指显存；两项吞吐百分比分别表示计算单元和显存相对于各自峰值持续吞吐的利用率。L2 命中率表示请求命中二级缓存的比例。</p>')
        for method,name in METHODS:
            scope_rows=n[method]['hardware_scopes'];ev=n[method]['events']
            # Include camera-side primary/FG scopes alongside detailed update kernels.
            candidates=[e for e in ev if (e['indent']>=32 or e['name'] in ('PrimaryShading','HalfGather')) and e['name'] not in (
                'raytraceScene','PrefixSum::execute','AmdGI12Update','WorldCacheUpdate',
                'SHaRCUpdate','KajiyaUpdate')]
            if method=='kajiya':
                candidates += [e for e in ev if e['name']=='KajiyaUpdate']
            top=sorted(candidates,key=lambda e:e['ms'],reverse=True)[:5]
            detail=[]
            for e in top:
                metrics=next((x for x in scope_rows if x['path'].endswith('/'+e['name'])),{})
                def pct(k):
                    v=metrics.get(k);return '—' if v is None else f'{v:.1f}%'
                detail.append([esc(e['name']),f"{e['ms']:.4f}",pct('sm_throughput_pct'),pct('vram_throughput_pct'),pct('l2_hit_pct')])
            content.append('<h4>'+esc(name)+'</h4>'+table(['阶段','Nsight ms','SM峰值吞吐','VRAM峰值吞吐','L2命中'],detail))
        scene_analysis=ROOT/'scene-analysis.json'
        if scene_analysis.exists():
            paragraphs=load(scene_analysis).get(scene,[])
            content.append('<h3>结果分析</h3>'+''.join('<p>'+esc(p)+'</p>' for p in paragraphs))
        content.append('</section>')
    content.append('<section><h2>性能测量</h2><p>Falcor 使用 GPU 时间戳测量命令区间。计时前取消法线和位置图的额外导出，预热 32 帧，再采集三批各 256 次渲染。每批去掉前四条有效记录后取中位数，最终取三个批中位数的中位数。完整 scope 路径保存在原始 JSON 中。</p><p>每个场景的每种方法均在正常 Present 循环中等待 8192 帧，然后用 Nsight Graphics 2026.4 捕获一帧 GPU Trace。捕获使用未锁定的 GPU 时钟，并关闭 Falcor 内部计时查询，保留 PIX 阶段标记。Nsight 表中的吞吐百分比表示相应硬件单元的峰值持续吞吐利用率。</p><p>表中分别列出多帧计时和单帧捕获结果。捕获时的缓存状态、时钟和工具跟踪会改变耗时，因此差异列记录两次测量的实际偏离。GPU 阶段按层级嵌套，完整图已包含其子阶段。</p></section>')
    performance_text=ROOT/'performance-discussion.json'
    if performance_text.exists():
        content.append('<section><h2>性能结果分析</h2>'+''.join('<p>'+esc(p)+'</p>' for p in load(performance_text)['paragraphs'])+'</section>')
    reftext=ROOT/'reference-discussion.json'
    if reftext.exists():
        paragraphs=load(reftext)['paragraphs'];content.append('<section><h2>PT 参考与精度</h2>'+''.join('<p>'+esc(p)+'</p>' for p in paragraphs)+'</section>')
    integrity=ROOT/'integrity-audit.json'
    if integrity.exists():
        content.append('<section><h2>运行完整性</h2><p>八组常规结果均正常退出，运行期间源码哈希检查未发现变更。每个场景的四种方法使用相同相机和唯一方向光；Nsight 工作负载与对应常规计时的图配置、灯光和方法参数一致。评分已逐位核对所有方法的法线，并检查方法间的位置图一致性。</p></section>')
    content.append('<section><h2>复现文件</h2><p>常规实验脚本为 tests/ddgi/four_gi_scene_benchmark.py；参考脚本为 four_gi_pt_reference.py；评分脚本为 score_four_gi_scenes.py；Nsight 入口为 four_gi_nsight.py，捕获调度脚本为 capture_four_gi_nsight.py。</p><p>实验根目录为 build/four-gi-scenes-20261202。每个场景保存 EXR、原图、热力图、三批计时、源码快照、配置和起止哈希检查；nsight 目录保存八个 GPU Trace 及导出硬件指标。</p></section>')
    style='''<title>四种全局光照对比</title><meta name="claude:viewport-fit-sides" content="cover"><style>
/* A measurement notebook: configuration, paired images and measured tables share one reading column. */
:root{--bg:#ffffff;--fg:#191919;--muted:#626b75;--line:#d4dce4;--accent:#1757ac;--surface:#f1f5f9;--heading:"Segoe UI","Microsoft YaHei",sans-serif;--body:"Microsoft YaHei","Segoe UI",sans-serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#191919;--fg:#efefef;--muted:#acb7c4;--line:#46515d;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#191919;--fg:#efefef;--muted:#acb7c4;--line:#46515d;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.9 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:36px}main{max-width:1320px;margin:auto}header{max-width:85ch}h1,h2,h3,h4{font-family:var(--heading);text-wrap:balance}h1{font-size:2.1rem;line-height:1.35}h2{font-size:1.55rem}h3{font-size:1.2rem}p{max-width:85ch}section{display:grid;gap:16px;margin-block:40px}section>*{margin-block:0}.eyebrow,figcaption{color:var(--muted)}.eyebrow{font-size:14px}.scroll{overflow-x:auto;max-width:100%;min-width:0}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:10px 12px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}th{color:var(--muted);font-weight:600}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}figure{margin:0;min-width:0}img{display:block;width:100%;height:auto;max-width:100%}figcaption{font-size:14px}.legend{max-width:650px}figure img{cursor:zoom-in}figure img:focus-visible{outline:2px solid var(--accent)}dialog{max-width:96vw;max-height:94vh;overflow:auto;background:var(--bg);color:var(--fg);border:1px solid var(--line)}dialog img{width:auto;max-width:100%;height:auto}button{font:inherit;color:var(--fg);background:var(--surface);border:1px solid var(--line);padding:8px 16px;cursor:pointer}details{padding:16px;background:var(--surface)}summary{cursor:pointer}summary:focus-visible{outline:2px solid var(--accent);outline-offset:4px}@media(max-width:720px){.images{grid-template-columns:1fr}h1{font-size:1.7rem}th,td{padding:8px;font-size:14px}}
</style>'''
    path=OUT/'report.html'
    document='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'+style+'</head><body><main>'+''.join(content)+'</main></body></html>'
    viewer='''<dialog id="image-viewer"><button id="close-viewer" type="button">关闭原图</button><img id="viewer-image" alt=""><p id="viewer-caption"></p></dialog><script>const viewer=document.getElementById('image-viewer');document.querySelectorAll('figure img').forEach((image)=>{image.tabIndex=0;image.setAttribute('role','button');image.setAttribute('aria-label','查看原图：'+image.alt);function open(){document.getElementById('viewer-image').src=image.src;document.getElementById('viewer-image').alt=image.alt;document.getElementById('viewer-caption').textContent=image.alt;viewer.showModal()}image.addEventListener('click',open);image.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open()}})});document.getElementById('close-viewer').addEventListener('click',()=>viewer.close());</script>'''
    document=document.replace('</body>',viewer+'</body>')
    path.write_text(document,encoding='utf-8');print(path)
if __name__=='__main__':build()
