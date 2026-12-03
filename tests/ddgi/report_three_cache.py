"""Concise local HTML report of the three-cache main experiment."""
from pathlib import Path
import argparse,json,html
NAMES={'worldcache':'Lumen World Cache','sharc':'SHaRC','kajiya':'Kajiya'}
CSS='''/* Tables lead; full-width inspection images follow each scene. */
:root{--bg:#f5f7fa;--fg:#202e3e;--muted:#526477;--line:#cad3df;--surface:#fff;--accent:#226780;--body:Segoe UI,Microsoft YaHei,sans-serif;--display:Bahnschrift,Microsoft YaHei,sans-serif;color-scheme:light}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#17212d;--fg:#e2eaf2;--muted:#acbacb;--line:#435365;--surface:#202e3e;--accent:#91cddd;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#17212d;--fg:#e2eaf2;--muted:#acbacb;--line:#435365;--surface:#202e3e;--accent:#91cddd;color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px}main{max-width:1240px;margin:auto}h1,h2,h3{font-family:var(--display);text-wrap:balance;line-height:1.3}h1{font-size:2rem}h2{margin-top:2.6rem}p{max-width:76ch}a{color:var(--accent)}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:10px 12px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}td:first-child,th:first-child{text-align:left}.scroll{overflow-x:auto}figure{margin:0;min-width:0}figcaption{color:var(--muted);font-size:.9rem}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}img{width:100%;max-width:100%;display:block}summary,button{cursor:pointer}details{margin-block:18px}small{color:var(--muted)}:focus-visible{outline:2px solid var(--accent);outline-offset:3px}@media(max-width:650px){.grid{grid-template-columns:1fr}}
'''
def image(path,label):return f'<figure><a href="{path}"><img loading="lazy" src="{path}" alt="{html.escape(label)}"></a><figcaption>{html.escape(label)}</figcaption></figure>'
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve();d=json.loads((root/'summary.json').read_text())
 out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>三算法质量与性能</title><style>'+CSS+'</style><body><main><h1>三算法质量与性能</h1><p>本轮比较各算法默认空间尺度下的稳定图像质量、GPU 时间和专属资源分配量。Kajiya 使用六帧分组轮转；WC 和 SHaRC 保留默认更新预算。</p><p>设备：RTX 5070，驱动 621.01；分辨率 1920×1080。每个场景只有一个强度为 50 的白色方向光，环境光和发光材质照明关闭。三个算法共用半分辨率 Final Gather（从可见表面追踪射线并查询缓存）与屏幕重建。</p>']
 for scene,label in [('sponza','Sponza'),('emerald','广场')]:
  rows=d['scenes'][scene];metrics=json.loads((root/scene/'scene-metrics.json').read_text());acc=metrics['accumulation']
  out += [f'<h2>{label}</h2><div class="scroll"><table><thead><tr><th>算法</th><th>HDR-FLIP ↓</th><th>线性 RGB MSE ↓</th><th>整图 ms</th><th>缓存更新 ms</th><th>FG＋重建 ms</th><th>资源 MiB</th></tr></thead><tbody>']
  for method,r in rows.items():out.append(f'<tr><td>{NAMES[method]}</td><td>{r["hdr_flip"]:.4f}</td><td>{r["mse"]:.7g}</td><td>{r["graph_ms"]:.3f}</td><td>{r["update_ms"]:.3f}</td><td>{r["fg_reconstruct_ms"]:.3f}</td><td>{r["resources"]["totalBytes"]/1048576:.2f}</td></tr>')
  conclusion=('Sponza 的两项质量指标给出不同排序：SHaRC 的 HDR-FLIP 最低，Kajiya 的线性误差最低。WC 的整图成本最低，因此该场景没有同时领先质量与耗时的算法。' if scene=='sponza' else '广场中 Kajiya 的两项质量误差均最低，其整图耗时比 WC 高约 0.50 ms。SHaRC 的资源分配量约为 WC 的 2.9 倍，画面差异可结合下方暗部与遮挡区域检查。')
  out.append('</tbody></table></div><p>'+conclusion+'</p><p>HDR-FLIP 评估高动态范围图像的视觉差异；MSE 是有效表面像素的线性 RGB 均方误差。两项数值越低，与 PT 越接近。</p><div class="grid">'+image(scene+'/pt-final.png','PT 参考'))
  for method in rows:out.append(image(f'{scene}/{method}-{acc}.png',NAMES[method]+'，稳定累积'))
  out.append('</div><details open><summary>与 PT 的 HDR-FLIP 误差热力图</summary><p>沿用 Magma 色表：黑紫表示低误差，橙黄表示高误差，统一范围 0–1。灰色背景不参与表面误差统计。</p><div class="grid">')
  for method in rows:out.append(image(f'{scene}/{method}-{acc}-hdr-flip.png',NAMES[method]+'，HDR-FLIP'))
  out.append(image(scene+'/legend-hdr-flip.png','统一色标')+'</div></details><details><summary>未累积单帧与线性误差图</summary><div class="grid">')
  for method in rows:
   out.append(image(f'{scene}/{method}-single.png',NAMES[method]+'，预热后单帧'))
   out.append(image(f'{scene}/{method}-{acc}-linear-hdr-rmse.png',NAMES[method]+'，逐像素 RGB RMSE / PT 亮度 P99'))
  out.append('</div></details>')
 out.append('<h2>资源分配</h2><p>显存按当前算法实际创建的缓冲区与纹理有效载荷统计，包括预分配但尚未使用的容量。MiB 按 1,048,576 字节换算。公共 FG、场景、加速结构和屏幕重建资源另由渲染器持有，因此未计入算法专属资源。驱动驻留、堆对齐和内部扫描工作区未计入。</p><div class="scroll"><table><tr><th>场景 / 算法</th><th>持久 MiB</th><th>临时 MiB</th><th>诊断 MiB</th></tr>')
 for scene,rows in d['scenes'].items():
  for method,r in rows.items():
   s=r['resources'];out.append(f'<tr><td>{scene} / {NAMES[method]}</td><td>{s["persistentBytes"]/1048576:.2f}</td><td>{s["scratchBytes"]/1048576:.2f}</td><td>{s["diagnosticBytes"]/1048576:.6f}</td></tr>')
 out.append('</table></div><h2>测量设置</h2><ul><li>每算法预热 8192 帧，再累积 16384 帧；保存半程图像检查末段变化。单帧图像在预热后保存。</li><li>性能测量关闭屏幕累积和几何辅助输出，预热 32 帧，再测三批各 256 帧。每批丢弃前四条记录，取中位数，再取三批中位数。FG 与重建使用逐帧配对求和。</li><li>整图时间包括可见性、GI、重建和显示；缓存更新与 FG 是其中的子阶段。</li><li>复用匹配的 PT，本轮新增 PT 用时为 0。Sponza 参考为 65536 spp，随机种子 1–8192，历史计算耗时未保存。广场参考为 11216 spp，种子 31001–32402，历史总耗时 210.04 秒。两者均未通过独立随机序列的噪声资格验证，微小质量差异应结合原图检查。</li><li>图像评分验证法线与参考逐位相同；广场同时验证位置。Sponza 历史参考缺少位置输出，只验证三算法之间的位置一致性。</li><li>上一轮密集缓存查询的候选响应帧数为 WC 63、SHaRC 60、Kajiya 68；方向积分误差超过门限，响应速度的匹配精度有限。</li></ul><h2>Nsight 单帧捕获</h2>')
 status=root/'nsight-status.json'
 if status.exists():
  ns=json.loads(status.read_text(encoding='utf-8'));out.append('<p>'+html.escape(ns['note'])+'</p>')
  if ns.get('success'):
   traces=json.loads((root/ns['results']).read_text(encoding='utf-8'))
   out.append('<div class="scroll"><table><tr><th>场景 / 算法</th><th>Nsight 整图 ms</th><th>缓存更新 ms</th><th>FG＋重建 ms</th><th>捕获文件</th></tr>')
   for key,value in traces.items():
    events=[e for e in value['events'] if e['name']=='RenderGraphExe::execute()']
    elapsed=f'{events[0]["ms"]:.3f}' if len(events)==1 else '见导出'
    path=Path(value['trace']).relative_to(root).as_posix()
    event_map={e['name']:e['ms'] for e in value['events']}
    update=next(event_map[n] for n in ('WorldCacheUpdate','SHaRCUpdate','KajiyaUpdate') if n in event_map)
    gather=event_map['HalfGather']+event_map['Reconstruct']
    out.append(f'<tr><td>{html.escape(key)}</td><td>{elapsed}</td><td>{update:.3f}</td><td>{gather:.3f}</td><td><a href="{path}">GPU Trace</a></td></tr>')
   out.append('</table></div>')
 else:out.append('<p>捕获状态待补充。</p>')
 out.append('<p><a href="summary.json">汇总数据</a> · <a href="sponza/scene-metrics.json">Sponza 原始指标</a> · <a href="emerald/scene-metrics.json">广场原始指标</a></p></main></body></html>')
 (root/'report.html').write_text(''.join(out),encoding='utf-8');print(root/'report.html')
if __name__=='__main__':main()
