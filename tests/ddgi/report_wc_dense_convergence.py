"""Local read-only report for the WC dense-query prototype; CPU only."""
from pathlib import Path
import argparse,json,html
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
meta=json.loads((D/'complete.json').read_text(encoding='utf-8'));data=json.loads((D/'metrics.json').read_text(encoding='utf-8'))
def esc(v):return html.escape(str(v),quote=True)
def table(headers,rows):return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</table></div>'
style='''<style>
/* Offline convergence notebook pairs per-training-frame measurements with dense-query images. */
:root{--bg:#ffffff;--fg:#191919;--muted:#606f7c;--line:#d3dce5;--accent:#1757ac;--surface:#f1f5f9;--display:"Segoe UI","Microsoft YaHei",sans-serif;--body:"Microsoft YaHei",sans-serif;--mono:Consolas,monospace}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#191919;--fg:#efefef;--muted:#aebcc9;--line:#465360;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#191919;--fg:#efefef;--muted:#aebcc9;--line:#465360;--accent:#84b9f3;--surface:#242b32;color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.85 var(--body);padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:32px}main{max-width:1200px;margin:auto}h1,h2{font-family:var(--display);text-wrap:balance}p{max-width:82ch}.scroll{overflow-x:auto;max-width:100%}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:9px;border-bottom:1px solid var(--line)}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}figure{margin:0;min-width:0}img{width:100%;height:auto}figcaption{color:var(--muted)}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-family:var(--mono)}a{color:var(--accent)}section{margin-block:32px}@media(max-width:700px){.images{grid-template-columns:1fr}}button{font:inherit}
</style>'''
q=data['convergence'];content=['<h1>World Cache 离线收敛评估</h1>','<p>本实验使用默认空间尺度与更新预算，方向光从 200 降到 25。每推进一个正常缓存训练帧，就以固定方向执行一次密集、只读的间接光查询。评估输出为 320×180，训练分辨率为 1920×1080。</p>']
content+=['<h2>测量结果</h2>',table(['项目','实测值'],[['有效 T90 帧',q['t90_frames'] if q['qualified'] else '未取得有效值'],['连续三帧首次过线',q['observed_crossing_frames']],['精度／端点资格',', '.join(q['reasons']) or '通过'],['积分差异／灯光变化幅度',f"{data['precision_floor_over_amplitude']:.4f}"],['端点漂移／灯光变化幅度',f"{data['late256_drift_over_amplitude']:.4f}"],['离线查询总用时 秒',f"{data['query_wall_seconds_total']:.2f}"],['正常训练总用时 秒',f"{data['render_wall_seconds_total']:.2f}"]])]
content+=['<p>T90 使用逐像素线性 RGB 均方根误差。每帧查询结果接近该方法在新灯光下的晚期 256 方向结果时，误差应降到旧新状态差值的 10%，并连续三帧通过。这里没有使用 PT 参考，也没有按空间块平均。</p>','<p>64 方向、256 方向和另一组固定 64 方向在同一缓存状态上评估。它们之间的差异用于检查方向积分精度；晚期端点随后继续训练 64 帧，再检查端点是否稳定。</p>','<h2>只读验证</h2>',table(['检查','结果'],[['缓存指纹前后相同',meta.get('fingerprint_check',{}).get('unchanged')],['评估期间训练计数', '全部保持不变' if all(x['counters_unchanged'] for x in meta['evaluations']) else '出现变化'],['正常训练帧数',meta['normal_training_frames']],['评估次数',len(meta['evaluations'])]])]
content+=['<h2>每帧响应</h2>',table(['训练帧','误差／旧新变化幅度','相邻帧变化／幅度','评估用时 秒'],[[v['frame'],f"{v['normalized_rmse']:.5f}",f"{v['normalized_adjacent_rmse']:.5f}",f"{v['query_wall_seconds']:.4f}"] for v in data['curve']])]
content+=['<h2>间接光与误差图</h2><p>原图使用同一曝光。误差热图使用固定 Magma 色阶，黑紫表示低误差，橙黄表示高误差。</p><div class="images">']
for image in sorted((D/'images').glob('*.png')):
 if image.name in ('surface-mask.png','magma-legend.png'):continue
 content.append('<figure><a href="images/'+esc(image.name)+'"><img src="images/'+esc(image.name)+'" alt="'+esc(image.stem)+'" loading="lazy"></a><figcaption>'+esc(image.stem)+'</figcaption></figure>')
content+=['</div><h2>采样精度检查</h2>',table(['比较','线性 RGB RMSE'],[[k,f'{v:.8g}'] for k,v in data['quadrature_rmse'].items()]),'<h2>配置与文件</h2><pre>'+esc(json.dumps(data['config'],ensure_ascii=False,indent=2))+'</pre><p>缓存训练的光照输入截断保持默认值 40。评估耗时包含同步保存，独立于正常训练帧数。</p>']
document='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>World Cache 收敛评估</title>'+style+'</head><body><main>'+''.join(content)+'</main></body></html>'
(D/'report.html').write_text(document,encoding='utf-8');print(D/'report.html')
