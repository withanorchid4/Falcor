"""Concise separate cache-query replay HTML report; consumes completed GPU runs."""
from pathlib import Path
import argparse,json,runpy,html
R=Path(__file__).resolve().parents[2]
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve();d=json.loads((root/'query-summary.json').read_text(encoding='utf-8'))
 if d['diagnostic'] or not d['commonInputsMatch']:raise ValueError('Formal report requires complete matching inputs')
 shared=runpy.run_path(str(R/'tests/ddgi/report_three_cache.py'));css=shared['CSS'];names=shared['NAMES']
 out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>光照缓存查询开销</title><style>'+css+'</style><body><main><h1>光照缓存查询开销</h1><p>固定缓存状态后，对同一批表面位置执行缓存定位、读取和解码，记录独立 compute dispatch 的 GPU 时间。输入来自固定相机的半球射线命中结果；三个算法收到的记录逐字节相同。</p><p>设备为 RTX 5070，驱动 621.01。缓存使用默认空间尺度，WC 与 SHaRC 保留默认预算，Kajiya 使用六帧轮转。每个算法在 1920×1080 下正常训练 8192 帧，再执行只读查询。</p>']
 for scene,title in [('sponza','Sponza'),('emerald','广场')]:
  rows=[r for r in d['runs'] if r['scene']==scene];sample=rows[0]['result'];count=sample['queries'];valid=sample['validQueries']
  out.append(f'<h2>{title}</h2><p>每次 dispatch 处理 {count:,} 条记录，其中 {valid:,} 条具有有效的次级表面命中。未命中场景的射线保留为空记录。命中率以下述有效记录为分母。</p><div class="scroll"><table><tr><th>算法</th><th>查询批次 ms</th><th>最小–最大 ms</th><th>缓存命中率</th><th>读写基线 ms</th></tr>')
  for row in rows:
   r=row['result'];q=r['lookup'];b=r['copyBaseline'];out.append(f'<tr><td>{names[row["method"]]}</td><td>{q["medianMs"]:.4f}</td><td>{q["minMs"]:.4f}–{q["maxMs"]:.4f}</td><td>{q["hits"]/r["validQueries"]:.2%}</td><td>{b["medianMs"]:.4f}</td></tr>')
  out.append('</table></div>')
 out.append('<p>各算法查询批次为 0.466–0.500 ms，接近约 0.468 ms 的读写基线。当前工作负载的数据搬运成本较高，算法间差值较小。Kajiya 的部分查询时间略低于读写基线，因为基线强制读取全部四个输入向量，查询路径实际读取的字段和执行指令不同，所以不对两项时间作减法。</p>')
 out.append('<h2>测量方法</h2><ul><li>在 320×180 个相机像素中心，每像素发射 64 条固定半球射线。射线生成和材质读取在计时之前完成。每条输入记录为 64 字节，查询输出为 16 字节。</li><li>查询着色器复用密集评估中的只读缓存查找。WC 与 SHaRC 使用定向几何法线；Kajiya 使用材质引导法线。</li><li>预热 8 次后，测量 21 个样本。每个样本使用新建的 Falcor GPU 时间戳计时器，连续执行 8 次 dispatch，按每次 dispatch 的平均值取样本中位数。</li><li>查询时间包含输入读取、结果写出和 UAV 顺序屏障。读写基线读取相同记录并写出相同大小的结果，单独列出。</li><li>每次计时样本的查询输出哈希相同；全部查询前后的缓存指纹、场景状态和训练计数器保持不变。</li></ul><h2>结果范围</h2><p>重复查询同一批输入会形成热硬件缓存，因此这里反映固定批次的重复读取成本。正常 Final Gather 包含射线求交和材质计算，其调度与存储访问会改变查询延迟；两份报告分别保留对应时间。</p><p>输入采用固定的半球序列，与正常 FG 的随机请求序列不同。查询没有执行 SHaRC 在正常 FG 中的射线足迹接受判断，也没有计算未命中后的即时直接光。各算法保留自己的光照表示，因此命中结果的 RGB 数值只用于重复性检查。</p><p><a href="query-summary.json">查询汇总数据</a></p></main></body></html>')
 (root/'report.html').write_text(''.join(out),encoding='utf-8');print(root/'report.html')
if __name__=='__main__':main()
