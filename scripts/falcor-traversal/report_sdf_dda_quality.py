"""Write a compact local report from the measured accuracy summary."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
d=json.loads((ROOT/'实验报告/数据/SDF_DDA准确率速度1201.json').read_text(encoding='utf-8'))
lines=['# 朴素SDF与DDA命中准确率及速度', '',
'2026-12-01；RTX5070 12GB，驱动621.01，Falcor Release/D3D12。未修改SDF/DDA算法。', '',
'## 条件与口径', '',
'- 1920×1080，每像素1条固定相机主射线；Sponza/广场，cell0.2/0.4/0.8/1.6。没有使用二次射线。',
'- 每组合3个独立进程，各20轮预热、100轮正式，同轮随机顺序测sdf/dda/dda-absolute/hwrt；表中速度为3个进程中位数的中位数。GPU trace含相机生成、遍历和结果写出，不含建场、可视化及HWRT AS构建。',
'- 以不透明三角形HWRT为几何参考（不含alpha test）；SDF/DDA使用近似体素表示，因此差异包含表示误差，不全是步进错误。',
'- 召回率=共同命中/HWRT命中；精确率=共同命中/本算法命中。二者只比较命中mask，不保证命中了正确表面；深度差单列，只在双方命中像素计算。',
'- 额外命中是HWRT未命中但体素/场命中。DDA absolute仅是数值控制组，不是独立几何oracle。', '',
'## 速度', '', '| 场景 / cell | SDF ms | DDA ms | DDA absolute ms | HWRT ms |', '|---|---:|---:|---:|---:|']
for c in d['cases']:
 title='Sponza' if c['scene']=='sponza' else '广场'
 lines.append('| '+title+f" / {c['cell']:g}"+' | '+' | '.join(f"{c['modes'][n]['medianOfProcessMediansMs']:.4f}" for n in ['sdf','dda','dda-absolute','hwrt'])+' |')
lines+=['', '### 独立进程中位耗时范围', '', '| 场景 / cell | SDF min–max ms | DDA min–max ms | HWRT min–max ms |', '|---|---:|---:|---:|']
for c in d['cases']:
 vals=[]
 for n in ['sdf','dda','hwrt']:
  m=c['modes'][n];vals.append(f"{m['minProcessMedianMs']:.4f}–{m['maxProcessMedianMs']:.4f}")
 lines.append(f"| {c['scene']} / {c['cell']:g} | "+' | '.join(vals)+' |')
lines+=['', '## 对HWRT的命中与深度', '', '| 场景 / cell | 方案 | 召回率 | 精确率 | 漏检数 | 额外命中数 | 深度绝对误差P95 / 世界单位 |', '|---|---|---:|---:|---:|---:|---:|']
for c in d['cases']:
 title='Sponza' if c['scene']=='sponza' else '广场'
 for n in ['sdf','dda']:
  q=c['modes'][n]['processes'][0]['versusHwrt']
  lines.append(f"| {title} / {c['cell']:g} | {n.upper()} | {q['recall']*100:.5f}% | {q['precision']*100:.5f}% | {q['falseNegative']} | {q['falsePositive']} | {q['depthP95']:.5f} |")
lines+=['', '### 命中距离误差（不能以mask召回率替代）', '', '| 场景 / cell | 方案 | 深度绝对误差中位数 | P95 | 最大值 | 双方命中中误差≤1 cell比例 |', '|---|---|---:|---:|---:|---:|']
for c in d['cases']:
 for n in ['sdf','dda']:
  q=c['modes'][n]['processes'][0]['versusHwrt']
  lines.append(f"| {c['scene']} / {c['cell']:g} | {n.upper()} | {q['depthMedian']:.5f} | {q['depthP95']:.5f} | {q['depthMax']:.5f} | {q['depthWithinCellFraction']*100:.3f}% |")
lines+=['', '## 重复性、耗尽与适用边界', '']
for n in ['sdf','dda','dda-absolute','hwrt']:
 ps=[p for c in d['cases'] for p in c['modes'][n]['processes']]
 lines.append(f"- {n}：预算耗尽计数合计{sum(p['exhausted'] for p in ps)}（跨24次输出累加）；与同组合run0逐float4完全相同的后续进程{sum(p['exactOutputEqualsRun0'] for p in ps if p['repeat']>0)}/16。")
lines+=['- 上表准确率使用run0；各独立进程统计、全部100帧耗时和输出hash均保留在JSON，若重复输出不一致，应逐进程核对，不能将run0称为唯一结果。',
'- Sponza cell1.6是已知占用起点命中的退化档，不用于正常速度或质量优劣结论。',
'- SDF命中的是JFA/R8/三线性重建表面，DDA命中的是保守体素盒，都不是等精度三角形追踪。mask接近不能替代深度准确率。',
'- 仅一组固定主相机视角；不外推动态场景、GI二次射线、细小结构和任意边界输入。3个进程范围不作为统计置信区间。',
'- 大深度误差可能来自近处保守体素遮挡对远处三角形的替代，不能由mask高召回率推断正确命中了同一表面；本次未通过三角形/体素身份关联分解误差来源。', '',
'## DDA与absolute控制组的差异', '', '| 场景 / cell | 命中mask差异 | 双方命中深度最大差 / 世界单位 |', '|---|---:|---:|']
for c in d['cases']:
 q=c['modes']['dda']['processes'][0]['versusAbsoluteDda']
 lines.append(f"| {c['scene']} / {c['cell']:g} | {q['falseNegative']+q['falsePositive']} | {q['depthMax']:.6f} |")
lines+=['', '## 归档', '',
'- 数据：[SDF_DDA准确率速度1201.json](数据/SDF_DDA准确率速度1201.json)。',
'- 原始：`build/falcor-traversal/sdf-dda-quality-1201/results/`，含24进程的配置/日志/timings及四种float4输出；源码与插件指纹在manifest。',
'- 运行：`python scripts/falcor-traversal/run_sdf_dda_quality.py --output <新的输出目录>`。',
'- 汇总：`python scripts/falcor-traversal/analyze_sdf_dda_quality.py --input build/falcor-traversal/sdf-dda-quality-1201/results --output 实验报告/数据/SDF_DDA准确率速度1201.json`。', '']
p=ROOT/'实验报告/1201.SDF与DDA准确率速度.md';p.write_text('\n'.join(lines),encoding='utf-8');print(p)
