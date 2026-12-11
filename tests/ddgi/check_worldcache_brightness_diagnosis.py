"""Offline diagnosis checks and tables; uses existing PT and FG captures only."""
from pathlib import Path
import json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
def main():
    build=ROOT/'build';reference=build/'worldcache-fg-pt-brightness-01'
    pt=json.loads((reference/'checked.json').read_text())
    fg=json.loads((build/'worldcache-brightness-diagnosis-01/complete.json').read_text())
    stages=json.loads((build/'worldcache-gather-stages-01/complete.json').read_text())
    assert len(fg)==9 and len(stages)==6
    report={'ptReferenceDirectory':str(reference),'additionalPTSeconds':0,'views':[],'variants':[]}
    for v in pt['views']:
        mask=np.load(reference/('comparison-'+v['view']+'.npz'))['mask']
        original=np.load(reference/(v['view']+'-KajiyaRTDGI.npz'))
        row={'view':v['view'],'ptIndirectMean':v['ptIndirectMean'],'methods':{}}
        for r in (r for r in fg if r['view']==v['view']):
            assert not r['properties']['kajiyaRTDGIAO'] and not r['properties']['lumenScreenProbeAO']
            assert r['properties']['gatherLightingMode']=='CommonCache'
            assert r['stats']['cacheResourceStats']['backend']=='WorldCache'
            maps=np.load(build/'worldcache-brightness-diagnosis-01'/(v['view']+'-'+r['mode']+'.npz'))
            assert np.isfinite(maps['indirect']).all()
            assert np.max(np.linalg.norm(maps['position']-original['position'],axis=-1)[mask])<1e-4
            entry={'aoOffOverPT':r['indirectMean']/v['ptIndirectMean'],'warmupFrames':r['warmupFrames'],
                   'lastWarmupChange':r['warmupChecks'][-1]['relativeChange']}
            if r['mode']!='Traditional':
                entry['aoOnOverPT']=v['methods'][r['mode']]['indirectOverPT']
                s=next(s for s in stages if s['mode']==r['mode'] and s['view']==v['view'])
                entry['stagesOverPT']={k:value/v['ptIndirectMean'] for k,value in s['means'].items()}
                assert np.isfinite(list(entry['stagesOverPT'].values())).all()
            row['methods'][r['mode']]=entry
        report['views'].append(row)
    for folder in ('worldcache-variants-01','worldcache-variants-02','worldcache-reservoir-isolation-01'):
        directory=build/folder
        restored=json.loads((directory/'restored.json').read_text())
        for name,sha in restored.items():assert hashlib.sha256(Path(name).read_bytes()).hexdigest()==sha
        for variant in json.loads((directory/'complete.json').read_text()):
            for r in variant['results']:
                ref=next(v for v in pt['views'] if v['view']==r['view'])
                means={k:value for k,value in r['means'].items() if not k.startswith('candidate')}
                assert np.isfinite(list(means.values())).all()
                maps=np.load(directory/variant['name']/(r['view']+'-'+r['mode']+'.npz'))
                assert all(np.isfinite(maps[k]).all() for k in maps.files)
                item={'name':variant['name'],'view':r['view'],'means':means,
                      'stagesOverPT':{k:value/ref['ptIndirectMean'] for k,value in means.items()}}
                # Early candidate-only host estimates are invalid and deliberately
                # excluded; corrected control from group 02 is the reported one.
                if folder=='worldcache-variants-02' and 'candidateFullTraceMean' in r['means']:
                    value=r['means']['candidateFullTraceMean'];assert np.isfinite(value)
                    item['candidateFullTraceOverPT']=value/ref['ptIndirectMean']
                report['variants'].append(item)
    (build/'worldcache-brightness-diagnosis-01/checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
