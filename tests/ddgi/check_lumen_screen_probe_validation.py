"""Validate rendered images, cache isolation and accounting; report noise without claiming PT equivalence."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr
from check_fg_static_convergence import ceiling_reference

def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    data=json.loads((directory/'complete.json').read_text())
    assert data['noPT']
    rows=data['records']; assert len(rows)==240,len(rows)
    def read(tag,channel):
        files=list(directory.glob(tag+'.'+channel+'.*.exr'));assert len(files)==1,(tag,channel)
        return read_exr(files[0]).astype(np.float64)
    for row in rows:
        tag=row['tag'];stats=row['stats']
        color=read(tag,'GI.color')
        if '-sponza-budget-' not in tag:
            out=read(tag,'Accumulate.output')
            np.testing.assert_array_equal(out,color) # Internal filter bypass, no second accumulation.
        assert stats['comparisonLighting']
        assert stats['cacheResourceStats']['totalBytes']==0,(tag,stats['cacheResourceStats'])
        assert np.max(color[...,:3])>0,tag
    for backend in ('wc','sharc','kajiya'):
        np.testing.assert_allclose(read('backend-'+backend,'GI.indirect'),read('backend-ddgi','GI.indirect'),rtol=0,atol=1e-6)
    luma=np.array([.2126,.7152,.0722]);roi=(slice(30,90),slice(40,120))
    report={'noPT':True,'captures':len(rows),'backendSelectorsIdentical':True,'modes':{}}
    for mode in ('LumenScreenProbeGather','KajiyaRTDGI'):
        def sequence(stage,count,channel='GI.indirect'):
            return np.stack([read(mode+'-'+stage+'-%02d'%i,channel)[roi][...,:3] for i in range(count)])
        static=sequence('static',32);pan=sequence('pan',32);stop=sequence('stop',16)
        positions=read(mode+'-static-00','Visibility.posW')[roi][...,:3]
        reference=ceiling_reference(positions,64)
        relative=float(np.sqrt(np.mean((np.mean(static@luma,axis=0)-reference)**2))/reference.mean())
        assert relative<.1,(mode,'controlled diffuse mean outside 10% tolerance',relative)
        temporal=lambda x:float(np.sqrt(np.mean(np.var(x@luma,axis=0,ddof=1))))
        metal=sequence('metal',16,'GI.color')
        assert float(metal.mean())>.01,(mode,'direct specular lost')
        raw_metal=sequence('metal',16,'GI.unfilteredColor')
        assert temporal(metal)<temporal(raw_metal)*.5,(mode,'common direct temporal did not reduce noise')
        mirror_rows=[r for r in rows if r['tag'].startswith(mode+'-mirror-')]
        assert any(r['stats']['gatherHitSpecularRays']>0 for r in mirror_rows),(mode,'delta B provider not exercised')
        budget=[r['stats'] for r in rows if r['tag'].startswith(mode+'-sponza-budget-')]
        counters={name:float(np.mean([r[name] for r in budget])) for name in
            ('gatherCandidateRays','gatherValidationRays','gatherShadowRays','gatherPrimaryShadowRays',
             'gatherPrimarySpecularRays','gatherHitSpecularRays','gatherOcclusionRays')}
        timing=json.loads((directory/(mode+'-timing.json')).read_text())
        prefix='Lumen' if mode=='LumenScreenProbeGather' else 'KajiyaRTDGI'
        stages={key.split('/')[-2]:value['stats']['mean'] for key,value in timing['capture']['events'].items()
                if key.endswith('/gpu_time') and key.split('/')[-2].startswith(prefix)}
        common={key.split('/')[-2]:value['stats']['mean'] for key,value in timing['capture']['events'].items()
                if key.endswith('/gpu_time') and key.split('/')[-2]=='ComparisonDirectTemporal'}
        assert stages and all(v>=0 for v in stages.values())
        events=timing['capture']['events']
        pass_gpu=next(v['stats']['mean'] for k,v in events.items() if k.endswith('/GI/gpu_time'))
        primary_gpu=next(v['stats']['mean'] for k,v in events.items() if k.endswith('/GI/PrimaryShading/gpu_time'))
        report['modes'][mode]={'staticTemporalRMS':temporal(static),'panTemporalRMS':temporal(pan),
            'stopTemporalRMS':temporal(stop),'metalDirectTemporalRMS':temporal(metal),
            'metalRawDirectTemporalRMS':temporal(raw_metal),
            'analyticRelativeRMSErrorOfStaticMean':relative,'rayCountsPerFrame':counters,
            'totalRaysPerFrame':sum(counters.values()),'fgGpuMilliseconds':sum(stages.values()),
            'stageGpuMilliseconds':stages,'passGpuMilliseconds':pass_gpu,
            'primaryShadingMilliseconds':primary_gpu,'fgWithPassOverheadMilliseconds':pass_gpu-primary_gpu,
            'commonDirectTemporalMilliseconds':common,
            'timingFrames':timing['capture']['frame_count'],'preparationSeconds':timing['preparationSeconds']}
    report['note']='Temporal RMS is fluctuation, not ground-truth error. Analytic reference is a finite ceiling, not PT. Timing excludes counter atomics/readback. Native short-range AO choices differ and are counted separately.'
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
