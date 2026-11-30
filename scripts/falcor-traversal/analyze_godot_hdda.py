"""Summarize Godot-aligned vs preserved floating packed camera-ray benchmark."""
import hashlib,json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'build/falcor-traversal/godot-aligned-1130'
def compare(a,b,cell):
    both=(a[:,2]>0)&(b[:,2]>0); d=np.abs(a[both,0]-b[both,0])
    return dict(hit_mismatch=int(np.count_nonzero(a[:,2]!=b[:,2])),both_hit=int(both.sum()),depth_delta_p95=float(np.quantile(d,.95)),depth_delta_max=float(d.max(initial=0)),depth_over_cell=int(np.count_nonzero(d>cell)),exact_float4=bool(np.array_equal(a,b)))
def main():
    suite=json.loads((OUT/'comparison/suite.json').read_text())
    rows=[]
    for c in suite['cases']:
        folder=OUT/'comparison'/c['scene']/f"cell-{c['cell']:g}"
        pix={n:np.fromfile(folder/(n+'.bin'),np.float32).reshape(-1,4) for n in c['algorithms']}
        modes={}
        for n,a in pix.items():
            assert np.isfinite(a).all()
            times=[s['traceMs'] for s in c['samples'][n]]
            modes[n]=dict(median_ms=float(np.median(times)),p95_ms=float(np.quantile(times,.95)),samples=times,visits_mean=float(a[:,1].mean(dtype=np.float64)),exhausted=int(np.count_nonzero(a[:,3].astype(np.uint32)&2)),against_absolute=compare(a,pix['dda-absolute'],c['cell']))
        old=ROOT/'build/falcor-traversal/fast-hdda-vvgi-1127/comparison'/c['scene']/f"cell-{c['cell']:g}"/'hdda-packed.bin'
        regression=compare(pix['hdda-packed-legacy'],np.fromfile(old,np.float32).reshape(-1,4),c['cell'])
        newms=modes['hdda-packed']['median_ms']; oldms=modes['hdda-packed-legacy']['median_ms']
        row=dict(scene=c['scene'],cell=c['cell'],modes=modes,new_against_legacy=compare(pix['hdda-packed'],pix['hdda-packed-legacy'],c['cell']),legacy_historical=regression,new_over_legacy=newms/oldms)
        rows.append(row)
        print(c['scene'],c['cell'],'new',newms,'legacy',oldms,'ratio',newms/oldms,'correctness',row['new_against_legacy'])
    path=ROOT/'实验报告/数据/Godot_HDDA对齐对比.json'
    # Preserve the measurement-era hash snapshot; do not relabel old timings with
    # current sources after QA-only fixes or edits by another working session.
    source=json.loads(path.read_text(encoding='utf-8'))['source_sha256'] if path.exists() else {}
    if not source: raise RuntimeError('Missing benchmark source snapshot; archive it at measurement time')
    qa=json.loads((OUT/'qa-v2/verification.json').read_text(encoding='utf-8'))
    qa_legacy=json.loads((OUT/'qa/verification.json').read_text(encoding='utf-8'))
    qa_legacy['coverage_correction']='Legacy QA checked hit visits only; ordinary miss visits were discarded. Superseded by qa-v2.'
    result=dict(target='Godot da1410fa debug default 10-bit, single-volume core',device='RTX 5070',backend='D3D12',resolution=[1920,1080],warmup=20,frames=100,scope='GPU camera generation+trace; excludes build and visualization; randomized every round',qa=qa,qa_legacy=qa_legacy,cases=rows,source_sha256=source,source_snapshot_scope='source_sha256 is benchmark-era snapshot; qa.final_qa_source_sha256 is final QA snapshot, not a claim about concurrent later working-tree edits')
    path=ROOT/'实验报告/数据/Godot_HDDA对齐对比.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__':main()
