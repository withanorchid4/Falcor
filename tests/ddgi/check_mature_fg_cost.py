"""Summarize repeated GPU timing, ray counts and allocated working-resource payload."""
from pathlib import Path
import argparse,json
import numpy as np

def check(directory):
    directory=Path(directory);assert not (directory/'failure.txt').exists()
    data=json.loads((directory/'complete.json').read_text())
    assert len(data['timings'])==12 and len(data['budgets'])==4
    groups={}
    for row in data['timings']:
        assert not row['ao'] and not row['properties']['lumenScreenProbeAO'] and not row['properties']['kajiyaRTDGIAO']
        assert row['properties']['comparisonLighting'] and not row['properties']['gatherRayStats']
        capture=json.loads((directory/row['captureFile']).read_text());events=capture['events']
        def event(suffix):
            found=[v for k,v in events.items() if k.endswith(suffix)]
            assert len(found)==1,(suffix,len(found));return found[0]
        full=np.asarray(event('/GI/gpu_time')['records'],float)
        primary=np.asarray(event('/GI/PrimaryShading/gpu_time')['records'],float)
        assert len(full)==len(primary)==768 and np.isfinite(full).all() and np.all(full>0)
        frame=np.asarray(event('/onFrameRender/gpu_time')['records'],float)
        fg=full-primary;assert np.all(fg>=-1e-5)
        stages={k.split('/')[-2]:v['stats']['mean'] for k,v in events.items() if
                k.endswith('/gpu_time') and k.split('/')[-2].startswith(('LumenScreen','LumenShort','KajiyaRTDGI'))}
        if not row['ao']: assert not any(k.startswith('LumenShort') or k=='KajiyaRTDGIAO' for k in stages)
        key=(tuple(row['resolution']),row['mode'],row['ao'])
        groups.setdefault(key,[]).append({'full':full,'primary':primary,'fg':fg,'frame':frame,'stages':stages,
            'preparationSeconds':row['preparationSeconds']})
    results=[]
    counter_names=['gatherCandidateRays','gatherValidationRays','gatherShadowRays',
        'gatherPrimaryShadowRays','gatherPrimarySpecularRays','gatherHitSpecularRays','gatherOcclusionRays']
    for (resolution,mode,ao),runs in groups.items():
        assert len(runs)==3
        budget=next(b for b in data['budgets'] if tuple(b['resolution'])==resolution and b['mode']==mode and b['ao']==ao)
        samples=budget['samples'];assert len(samples)==12
        for s in samples:
            assert s['finite']
            if not ao:assert s['gatherOcclusionRays']==0
            key='lumenScreenProbeStageMask' if mode=='LumenScreenProbeGather' else 'kajiyaRTDGIStageMask'
            assert s[key]==(131071 if ao else 32767 if mode=='LumenScreenProbeGather' else 123391)
        counters={k:float(np.mean([s[k] for s in samples])) for k in counter_names}
        memory_key='lumenScreenProbeAllocatedBytes' if mode=='LumenScreenProbeGather' else 'kajiyaRTDGIAllocatedTextureBytes'
        row={'resolution':list(resolution),'mode':mode,'ao':ao,'timedFrames':2304,
            'raysPerFrame':counters,'allRaysPerFrame':sum(counters.values()),
            'fgRaysPerFrame':sum(v for k,v in counters.items() if k not in ('gatherPrimaryShadowRays','gatherPrimarySpecularRays')),
            'workingPayloadMiB':float(samples[-1][memory_key])/1048576,
            'sharedDirectHistoryMiB':resolution[0]*resolution[1]*80/1048576,
            'stageGpuMeanMs':{k:float(np.mean([r['stages'][k] for r in runs])) for k in runs[0]['stages']},
            'preparationSeconds':sum(r['preparationSeconds'] for r in runs)}
        for metric in ('full','primary','fg','frame'):
            values=np.concatenate([r[metric] for r in runs]);means=[float(r[metric].mean()) for r in runs]
            row[metric+'GpuMs']={'mean':float(values.mean()),'median':float(np.median(values)),
                'p95':float(np.quantile(values,.95)),'repeatMeans':means,
                'repeatMeanRelativeRange':(max(means)-min(means))/float(np.mean(means))}
        results.append(row)
    report={'results':results,'noPT':True,'note':'FG GPU remainder = full GI pass minus shared primary shading; includes dispatch/copy/barrier overhead. Working payload excludes shared primary history, render-graph buffers, immutable sampling textures, scene/AS, driver heaps and program allocations; retained AO allocation is included even when disabled.'}
    monitoring=directory/'monitor-summary.json'
    if monitoring.exists():
        report['monitoring']=json.loads(monitoring.read_text())
        assert not report['monitoring']['otherFalcorMogwaiDetected'] and report['monitoring']['exitCode']==0
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    for r in results:
        print('%s %s AO=%s FG %.4f ms, full %.4f ms, repeat range %.1f%%, FG rays %.0f, work %.1f MiB'%
            ('x'.join(map(str,r['resolution'])),r['mode'],r['ao'],r['fgGpuMs']['mean'],r['fullGpuMs']['mean'],
             100*r['fgGpuMs']['repeatMeanRelativeRange'],r['fgRaysPerFrame'],r['workingPayloadMiB']))
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);check(p.parse_args().directory)
