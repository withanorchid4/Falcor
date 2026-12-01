# Historical offline analysis of pre-cleanup archives; not a current benchmark runner.
"""Summarize native timings and compare raw camera-ray outputs with the old suite."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[2]

def distribution(values):
    a=np.asarray(values,dtype=np.float64)
    return dict(median=float(np.median(a)),p95=float(np.quantile(a,.95)),min=float(a.min()),max=float(a.max()))

def compare(a,b,cell):
    both=(a[:,2]>0)&(b[:,2]>0)
    delta=np.abs(a[both,0]-b[both,0])
    return dict(rays=len(a),both_hit=int(both.sum()),hit_mismatch=int(np.count_nonzero(a[:,2]!=b[:,2])),
                depth_delta_median=float(np.median(delta)) if len(delta) else 0,
                depth_delta_p95=float(np.quantile(delta,.95)) if len(delta) else 0,
                depth_delta_max=float(delta.max(initial=0)),depth_delta_over_cell=int(np.count_nonzero(delta>cell)))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',type=Path,default=ROOT/'build/falcor-traversal/brixelizer-integrated')
    ap.add_argument('--output',type=Path,default=ROOT/'实验报告/数据/Falcor_Brixelizer追踪对比.json')
    args=ap.parse_args();native=json.loads((args.input/'suite.json').read_text(encoding='utf-8'))
    old=json.loads((ROOT/'实验报告/数据/ROMA对比.json').read_text(encoding='utf-8'))
    lookup={(c['scene'],c['configuration']):c['report'] for c in old['cases']}
    brix_path=ROOT/'实验报告/数据/Brixelizer步进对比.json'
    brix_old=json.loads(brix_path.read_text(encoding='utf-8')) if brix_path.exists() else {'runs':[]}
    brix_lookup={(r['scene'],r['cell_size']):r for r in brix_old['runs']}
    previous_native_path=ROOT/'实验报告/数据/Falcor追踪实验对比.json'
    previous_native=json.loads(previous_native_path.read_text(encoding='utf-8')) if previous_native_path.exists() else {'cases':[]}
    previous_lookup={(r['scene'],r['cell']):r for r in previous_native['cases']}
    rows=[]
    for c in native['cases']:
        previous=lookup[(c['scene'],f"cell-{c['cell']:g}")];old_rows={r['name']:r for r in previous['rows']}
        folder=args.input/'run-0'/c['scene']/f"cell-{c['cell']:g}"
        control=np.fromfile(folder/'dda-absolute.bin',np.float32).reshape(-1,4)
        modes={};pixels={}
        old_brix=brix_lookup.get((c['scene'],c['cell']))
        brix_names={'brixelizer':'brixelizer-atlas','brixelizer-dense':'brixelizer-dense','brixelizer-atlas-8':'brixelizer-atlas-8'}
        for name,samples in c['samples'].items():
            a=np.fromfile(folder/(name+'.bin'),np.float32).reshape(-1,4)
            pixels[name]=a
            r={k:distribution([s[k] for s in samples]) for k in ('traceMs','visualizeMs','steadyPassMs')}
            r['trace_ms_samples']=[s['traceMs'] for s in samples]
            r['hit_fraction']=float(np.mean(a[:,2]>0));r['visits_mean']=float(np.mean(a[:,1]));r['visits_max']=float(a[:,1].max())
            r['exhausted_rays']=int(np.count_nonzero(a[:,3].astype(np.uint32)&2))
            r['flag0_rays']=int(np.count_nonzero(a[:,3].astype(np.uint32)&1))
            if name.startswith('brixelizer'):r['local_cap_rays']=r['flag0_rays']
            assert r['exhausted_rays']==0,(c['scene'],c['cell'],name,r['exhausted_rays'])
            previous_mode=previous_lookup.get((c['scene'],c['cell']),{}).get('modes',{}).get(name)
            if previous_mode:
                r['previous_native_trace_ms']=previous_mode['traceMs']['median']
                r['native_over_previous_native']=r['traceMs']['median']/r['previous_native_trace_ms']
                raw_previous=ROOT/'build/falcor-traversal/final-trace/run-0'/c['scene']/f"cell-{c['cell']:g}"/(name+'.bin')
                if raw_previous.exists():
                    before=np.fromfile(raw_previous,np.float32).reshape(-1,4)
                    r['previous_native_output_comparison']=compare(a,before,c['cell'])
                    r['previous_native_output_comparison']['exact_float4_equal']=bool(np.array_equal(a,before))
            if name in brix_names and old_brix:
                old_mode=next(x for x in old_brix['rows'] if x['name']==brix_names[name])
                r['old_trace_ms']=old_mode['median_ms'];r['native_over_old']=r['traceMs']['median']/r['old_trace_ms']
                raw=ROOT/'build/brixelizer-comparison'/c['scene']/f"cell-{c['cell']:g}"/(brix_names[name]+'.npy')
                if raw.exists():r['old_output_comparison']=compare(a,np.load(raw).reshape(-1,4),c['cell'])
            if name in old_rows:
                r['old_trace_ms']=old_rows[name]['gpu_ms_median'];r['native_over_old']=r['traceMs']['median']/r['old_trace_ms']
                old_file=ROOT/'build/roma-comparison'/c['scene']/f"cell-{c['cell']:g}"/(name+'.npy')
                r['old_output_comparison']=compare(a,np.load(old_file).reshape(-1,4),c['cell'])
            if name in ('dda','hdda','hdda-packed','fast-hdda'):r['absolute_dda_control']=compare(a,control,c['cell'])
            modes[name]=r
        brix_validation={}
        if 'brixelizer' in pixels:
            for name in pixels:
                if name.startswith('brixelizer'):modes[name]['sdf_comparison']=compare(pixels[name],pixels['sdf'],c['cell'])
            brix_validation['hardware_atlas_dense']=compare(pixels['brixelizer'],pixels['brixelizer-dense'],c['cell'])
            a=np.fromfile(folder/'brixelizer-dense-manual.bin',np.float32).reshape(-1,4)
            b=np.fromfile(folder/'brixelizer-atlas-manual.bin',np.float32).reshape(-1,4)
            manual=compare(a,b,c['cell']);assert manual['hit_mismatch']==0 and manual['depth_delta_max']<c['cell']*.001,manual
            assert not np.any(a[:,3]) and not np.any(b[:,3]),'Manual validation exhausted'
            brix_validation['manual_identical_weights']=manual
            assert c['grid']['brixelizerAtlasCheckedSamples']==8192
            cap=pixels['brixelizer-atlas-8'];full=pixels['brixelizer']
            brix_validation['eight_step_vs_full']=compare(cap,full,c['cell'])
            brix_validation['eight_step_vs_full']['lost_hits']=int(np.count_nonzero((full[:,2]>0)&(cap[:,2]==0)))
            brix_validation['old_sparse_build']=old_brix['sparse_build'] if old_brix else None
        rows.append(dict(brixelizer_validation=brix_validation,scene=c['scene'],cell=c['cell'],resolution=c['resolution'],camera=c['camera'],grid=c['grid'],
            generation=c['generation'],generation_summary={k:distribution([r[k] for r in c['generation']]) for k in c['generation'][0]},
            old_generation={k:v for k,v in previous['generation'].items() if k in ('triangles','generation_timings','generation_warmups','generation_repeats')},
            old_prepare_ms={r['name']:r.get('prepare_gpu_ms') for r in previous['rows']},modes=modes))
    sources={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
             for folder in ('Source/RenderPasses/RayTraversalExperiment','scripts/falcor-traversal') for p in (ROOT/folder).iterdir() if p.is_file()}
    result=dict(device='NVIDIA GeForce RTX 5070 12GB',native_backend='D3D12',old_backend='wgpu/Vulkan',warmup=20,frames=100,
        build_method=native['build_method'],build_runs=native['buildRuns'],
        timing_scope='GPU trace includes camera rays; steadyPassMs = trace + visualization; generation separate; HWRT AS build excluded',
        runtime='Current plugin built against compatible prebuilt Falcor 9.0 Release at C:/workspace/1116GitFalcor/Falcor; full engine was not rebuilt',
        comparison_rule='Hit mismatch counts all rays; depth deltas count only rays where both methods hit. Miss exit t is not a hit distance.',
        cases=rows,isolation=json.loads((ROOT/'build/falcor-traversal/isolation/verification.json').read_text()),
        qa=json.loads((ROOT/'build/falcor-traversal/qa/verification.json').read_text()),source_sha256=sources)
    args.output.parent.mkdir(exist_ok=True,parents=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(args.output)

if __name__=='__main__':main()
