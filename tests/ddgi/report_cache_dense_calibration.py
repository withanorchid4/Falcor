"""Combine cached-component dense-query results without claiming equal transport order."""
from pathlib import Path
import argparse,json,html
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root
esc=lambda x:html.escape(str(x),quote=True)
rows=json.loads((root/'summary.json').read_text(encoding='utf-8'))['runs']
style='''<style>/* Cached-component response measurements, one source-linked table and per-frame details. */
:root{--bg:#fff;--fg:#191919;--muted:#606f7c;--line:#d3dce5;--accent:#1757ac;--surface:#f1f5f9;--display:"Segoe UI","Microsoft YaHei",sans-serif;--body:"Microsoft YaHei",sans-serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#191919;--fg:#efefef;--muted:#aebcc9;--line:#465360;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#191919;--fg:#efefef;--muted:#aebcc9;--line:#465360;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.85 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px}main{max-width:1200px;margin:auto}h1,h2{font-family:var(--display);text-wrap:balance}p{max-width:82ch}.scroll{overflow-x:auto;max-width:100%}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:9px;border-bottom:1px solid var(--line)}a{color:var(--accent)}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-family:var(--mono)}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}img{width:100%;height:auto}figure{margin:0;min-width:0}@media(max-width:700px){.images{grid-template-columns:1fr}}
</style>'''
parts=['<h1>三种缓存密集查询校准</h1><p>本实验以 World Cache 的候选响应时间 63 帧为参照，调整 SHaRC 和 Kajiya 的更新预算。三种方法保持各自默认空间尺度。方向光从 200 降到 25；每推进一个缓存训练帧，就在 320×180 的全部像素上执行固定半球方向的只读密集查询。</p><p>World Cache 与 SHaRC 读取缓存中的表面出射光，Kajiya 读取方向光照并乘回命中表面的反照率。Kajiya 的即时局部直接光没有加入指标。每种方法分别接近自身的新稳态，查询失败的方向贡献为零，覆盖率另行保存。</p><h2>预算与候选响应</h2><div class="scroll"><table><tr><th>方法</th><th>更新预算</th><th>候选 T90 帧</th><th>精度验证 T90</th><th>方向差异／变化幅度</th><th>端点漂移／幅度</th></tr>']
for row in rows:
 parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [row['method'],row.get('budget','默认'),row['candidate_t90'],row['qualified_t90'] if row['qualified_t90'] is not None else '未取得有效值',f"{row['precision_ratio']:.4f}",f"{row['endpoint_ratio']:.4f}"])+'</tr>')
parts+=['</table></div><p>候选 T90 记录逐像素线性 RGB 均方根误差连续三帧低于旧新稳态差值 10% 的首次帧。方向积分差异超过这个门限时，候选值保留，但精度验证值为空。World Cache 63 帧本身也尚未通过全部方向采样精度检查。</p>']
for row in rows:
 path=Path(row['source']);d=json.loads(path.read_text(encoding='utf-8'));parts.append('<h2>'+esc(row['method'])+' · '+esc(row.get('budget','默认'))+'</h2><p>资格状态：'+esc(', '.join(row['reasons']) or '通过')+'</p><div class="scroll"><table><tr><th>训练帧</th><th>误差／旧新变化幅度</th></tr>')
 for v in d['curve']:
  if v['frame'] in (1,8,16,32,48,63,64,80,96,128):parts.append('<tr><td>'+str(v['frame'])+'</td><td>'+f"{v['normalized_rmse']:.5f}"+'</td></tr>')
 parts.append('</table></div>')
 import os
 image_root=path.parent/'images';parts.append('<div class="images">')
 for name in ('old-64.png','frame-064-64.png','final-256.png'):
  image=image_root/name
  if image.exists():
   relative=os.path.relpath(image,root).replace('\\','/');parts.append('<figure><a href="'+esc(relative)+'"><img src="'+esc(relative)+'" alt="'+esc(name)+'" loading="lazy"></a><figcaption>'+esc(name)+'</figcaption></figure>')
 parts.append('</div><p>数据文件：'+esc(path)+'</p>')
(root/'report.html').write_text('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>缓存密集查询校准</title>'+style+'</head><body><main>'+''.join(parts)+'</main></body></html>',encoding='utf-8');print(root/'report.html')
