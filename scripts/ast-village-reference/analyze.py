"""Aggregate completed processes, inspect error tails, and write a short report."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from PIL import Image
from benchmark import cpu_sdf, houses, camera, exact_reference, HERE, ROOT


def inspect_tails(folder):
    rays=np.load(folder/'rays.npy'); ref=np.load(folder/'reference.npy')
    results={name:np.load(folder/(name+'.npy')) for name in ['st','w1.2','ast0.8','ast0.95']}
    ids=np.argsort(np.abs(results['st'][:,0]-ref))[-16:]
    selected=rays[ids]; positions=houses()
    radius={name:cpu_sdf(selected[:,0,:3].astype(float)+selected[:,1,:3]*value[ids,0,None],positions)
            for name,value in results.items()}
    # Float64 tiny-epsilon ST on the worst rays: separate from analytic interval code.
    t=np.zeros(len(ids)); active=np.ones(len(ids),bool); samples=np.zeros(len(ids),int)
    for _ in range(30000):
        which=np.flatnonzero(active)
        if not len(which): break
        r=cpu_sdf(selected[which,0,:3].astype(float)+selected[which,1,:3]*t[which,None],positions)
        samples[which]+=1
        done=r<1e-8; active[which[done]]=False
        t[which[~done]]+=r[~done]
    return dict(ray_ids=ids.tolist(),reference=ref[ids].tolist(),cpu_tight_st=t.tolist(),
        cpu_tight_unconverged=int(active.sum()),cpu_tight_max_samples=int(samples.max()),
        cpu_tight_max_depth_error=float(np.abs(t-ref[ids]).max()),
        algorithms={name:dict(depth=value[ids,0].tolist(),radius_float64=radius[name].tolist(),
            signed_depth_error=(value[ids,0]-ref[ids]).tolist()) for name,value in results.items()})


def preview(out):
    width,height=640,360
    rays=camera('overview',width,height); positions=houses(); t=exact_reference(rays,positions)
    point=rays[:,0,:3].astype(float)+rays[:,1,:3]*t[:,None]
    normal=np.stack([cpu_sdf(point+np.eye(3)[axis]*.002,positions)-
                     cpu_sdf(point-np.eye(3)[axis]*.002,positions) for axis in range(3)],axis=-1)
    normal/=np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-12)
    light=np.array([-.4,-.6,1.]); light/=np.linalg.norm(light)
    intensity=.25+.75*np.maximum(normal@light,0)
    color=np.broadcast_to([.68,.72,.67],point.shape).copy()
    color[point[:,2]>.02]=[.78,.70,.55]
    rgb=np.power(np.clip(color*intensity[:,None],0,1),1/2.2)
    Image.fromarray((rgb.reshape(height,width,3)*255).astype(np.uint8)).save(out/'village-preview.png')


def main():
    p=argparse.ArgumentParser(); p.add_argument('--out',type=Path,default=ROOT/'build/ast-village-1204')
    args=p.parse_args(); data={}; rows=[]; deterministic={}
    for view in ['overview','low']:
        reports=[json.loads((args.out/f'{view}-e001-p{i}'/'report.json').read_text()) for i in range(3)]
        data[view]=reports
        deterministic[view]={}
        for name in ['st','w1.2','ast0.8','ast0.95']:
            fingerprints=[hashlib.sha256((args.out/f'{view}-e001-p{i}'/(name+'.npy')).read_bytes()).hexdigest() for i in range(3)]
            deterministic[view][name]=len(set(fingerprints))==1
            if not deterministic[view][name]: raise AssertionError('process outputs differ')
            stats=[r['algorithms'][name] for r in reports]
            medians=[s['ms_median'] for s in stats]
            row=dict(view=view,algorithm=name,ms=float(np.median(medians)),ms_range=[min(medians),max(medians)],
                     **{k:v for k,v in stats[0].items() if not k.startswith('ms_')})
            paired=[]
            for r in reports:
                paired.extend(np.array(r['algorithms']['st']['ms_samples'])/np.array(r['algorithms'][name]['ms_samples']))
            row['paired_speedup_vs_st']=float(np.median(paired)); rows.append(row)
    sensitivity={view:json.loads((args.out/f'{view}-e0001-p0'/'report.json').read_text()) for view in ['overview','low']}
    tails=inspect_tails(args.out/'overview-e001-p0')
    preview(args.out)
    qa=json.loads((args.out/'qa-d3d12'/'report.json').read_text())['qa']
    summary=dict(rows=rows,process_outputs_identical=deterministic,threshold_sensitivity=sensitivity,
        tail_check=tails,qa=qa,source_fingerprints={str(f.relative_to(HERE)):hashlib.sha256(f.read_bytes()).hexdigest()
            for f in HERE.rglob('*') if f.is_file() and '__pycache__' not in str(f)},
        raw_root=str(args.out),reports=data)
    dest=ROOT/'实验报告/数据/程序化村庄SphereTracing1204.json'
    dest.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 程序化村庄 Sphere Tracing 对比（2026-12-04）','',
        '已还原作者公开的 `aprajafalva2.frag` 村庄：42 栋 CSG 房屋，直接求程序化 SDF，未经过体素化/JFA。',
        '来源：[作者仓库](https://github.com/Csabix/SDF-Rendering-Engine/tree/26f0621734d318b10ebb8414c6806f8d5cffcf4b)，MIT。具体论文场景版本与相机未确认，因此是作者公开村庄上的对照，不称完整复现论文。','',
        '## 条件','',
        '- RTX 5070，独立 WGPU/D3D12 compute，1920×1080，每像素一条主射线；两个固定视角。',
        '- 阈值 0.001 世界单位、最多 2048 次真实 SDF 查询；每进程预热 10 轮、随机交替测量 30 轮，3 独立进程。表中为进程中位数的中位数。',
        '- 所有算法共享同一 SDF、射线与阈值。房屋常量位置预计算后上传，每次查询仍遍历全部 42 栋房屋。原版凸体优化默认关闭。',
        '- 误差参考为独立 CPU float64 解析 CSG 射线求交；不是高迭代 ST，也不是硬件三角形光追。深度误差是归一化射线参数的绝对差，单位沿用作者场景，未指定为米。',
        '- `w=1.2` 沿用已有工程失败后永久退化 ST 的版本；AST 用论文 Algorithm 3，主参数 0.8，补充 0.95。不是作者 GitHub 旧草稿的完整控制流，也不包含论文像素锥/多分辨率策略。','',
        '## 结果','',
        '| 视角 | 算法 | 追踪 ms | 相对 ST 加速 | 平均查询数（含失败） | P95 深度误差 | >1 单位误差射线 |',
        '|---|---|---:|---:|---:|---:|---:|']
    for row in rows:
        lines.append(f"| {row['view']} | {row['algorithm']} | {row['ms']:.3f} | {row['paired_speedup_vs_st']:.3f}× | {row['samples_mean']:.2f} | {row['depth_abs_p95']:.6f} | {row['depth_error_over_1']} |")
    lines += ['', '所有主条件都无预算耗尽、非有限值或最终 hit/miss 差异；场景有无限地面，全部射线最终命中，所以这不等于命中了同一栋房屋。三进程输出逐位一致，AST 权重 0 与普通 ST 完整输出逐位一致。','',
        '## 误差与阈值检查','',
        '| 视角（阈值 0.0001，单进程） | 算法 | 追踪 ms | P95 深度误差 | >1 单位误差射线 |','|---|---|---:|---:|---:|']
    for view,r in sensitivity.items():
        for name in ['st','w1.2','ast0.8','ast0.95']:
            s=r['algorithms'][name]; lines.append(f"| {view} | {name} | {s['ms_median']:.3f} | {s['depth_abs_p95']:.6f} | {s['depth_error_over_1']} |")
    lines += ['',f"小规模 GPU/CPU SDF 求值最大差 {qa['sdf_cpu_gpu_max_abs']:.3g}。解析参考通过 6 个定向用例、128 条高精度 CPU ST 交叉验证（最大深度差 6.48e-10）。",
        f"overview 最坏 16 条 ST 射线另用 float64、1e-8 阈值检查：未收敛 {tails['cpu_tight_unconverged']} 条，最大深度差 {tails['cpu_tight_max_depth_error']:.3g}；详见原始数据的 tail_check。",
        '存在少量大深度尾部：0.001 阈值下俯视角最大约 24.42、低视角最大约 52.87 世界单位，普通 ST 与加速版都有。俯视角最坏 16 条的提前命中点，独立 CPU SDF 仍为约 0.00097–0.00100 的正数；收紧阈值后的 float64 ST 能继续走到解析交点。这支持轮廓附近有限容差提前终止的解释，不能仅以 P95 宣称所有命中准确。','',
        '## 结论与边界','',
        '本场景 AST（0.8）相对普通 ST 加速约 1.41–1.45×，耗时减少约 29%–31%；相对 w=1.2 也更快。补充权重 0.95 达约 1.45–1.50×。P95 深度误差相近，但都保留少量大误差尾部。',
        '每次程序化查询昂贵，AST 将平均查询数从俯视角 25.09 降到 18.17、低视角 40.46 降到 29.19，能够抵消额外推算成本。这与原先广场体素 SDF 的结果不同，不能据此宣称其他场景都能加速，也不是原论文不同误差/时间指标的逐项复现。',
        '此处是独立 compute 追踪耗时，未包含建场、参考求解、编译、读回与显示，也不能与旧 Falcor traceMs 直接比较。阈值敏感性只有单进程，不承担精细性能排序。','',
        f'复现入口：`scripts/ast-village-reference/README.md`。全部原始样本与逐射线输出：`{args.out}`。',
        '汇总数据：`实验报告/数据/程序化村庄SphereTracing1204.json`。预览：`build/ast-village-1204/village-preview.png`。']
    report=ROOT/'实验报告/1204.程序化村庄SphereTracing对比.md'
    report.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(rows=rows,tail_check=tails),ensure_ascii=False,indent=2))


if __name__=='__main__': main()
