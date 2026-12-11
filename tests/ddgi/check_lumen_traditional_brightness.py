"""Measure linear HDR brightness, separating raw full-resolution GI and display input."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

LUMA=np.array([.2126,.7152,.0722])
def check(directory,partial=False):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    source=directory/('progress.json' if partial else 'complete.json')
    data=json.loads(source.read_text());rows=data if partial else data['records']
    finished=[r for r in rows if r['tag'].endswith('-31')]
    report={'noPT':True,'partial':partial,'cases':{}}
    images={}
    for record in finished:
        fixture,case=record['fixture'],record['case'];prefix=fixture+'-'+case
        def read(index,channel):
            files=list(directory.glob(prefix+'-%02d.'%index+channel+'.*.exr'));assert len(files)==1,(prefix,index,channel)
            value=read_exr(files[0])[...,:3].astype(np.float64)
            assert np.isfinite(value).all();return value
        indirect=np.stack([read(i,'GI.indirect') for i in range(32)])
        color=np.stack([read(i,'GI.color') for i in range(32)])
        output=read(31,'Accumulate.output')
        normals=read(31,'Visibility.normW')
        mask=np.linalg.norm(normals,axis=-1)>.5
        if fixture.startswith('ceiling'):
            mask[:]=False;mask[30:90,40:120]=True
        i=indirect.mean(0);c=color.mean(0)
        key=fixture+'/'+case
        report['cases'][key]={'indirectMean':float((i@LUMA)[mask].mean()),
            'rawColorMean':float((c@LUMA)[mask].mean()),
            'accumulatedColorMean':float((output@LUMA)[mask].mean()),
            'directMean':float(((c-i)@LUMA)[mask].mean()),
            'indirectTemporalRMS':float(np.sqrt(np.var(indirect@LUMA,axis=0,ddof=1)[mask].mean())),
            'visiblePixels':int(mask.sum()),'unsupportedPixels':record['stats']['lumenScreenProbeUnsupportedPixels'],
            'properties':record['properties']}
        images[key]=(i,c,mask)
    report['ratios']={}
    for fixture in sorted({r['fixture'] for r in finished}):
        cases=report['cases'];base=fixture+'/traditional'
        if base not in cases:continue
        report['ratios'][fixture]={case:cases[fixture+'/'+case]['indirectMean']/max(cases[base]['indirectMean'],1e-12)
            for case in ('traditional-nocache','lumen-off','lumen-on','kajiya-off') if fixture+'/'+case in cases}
        if fixture=='sponza':
            i,c,mask=images[base]
            direct=(c-i)@LUMA
            shadow=mask&(direct<max(float(np.percentile(direct[mask],95))*.05,1e-5))&((i@LUMA)>1e-4)
            report['sponzaShadow']={'pixels':int(shadow.sum()),'means':{}}
            for key,(indirect,_,_) in images.items():
                if key.startswith('sponza/'):
                    report['sponzaShadow']['means'][key.split('/')[1]]=float((indirect@LUMA)[shadow].mean())
    output=directory/('partial-metrics.json' if partial else 'checked.json')
    output.write_text(json.dumps(report,indent=2))
    print(json.dumps({'cases':{k:{n:v[n] for n in ('indirectMean','directMean','accumulatedColorMean','unsupportedPixels')} for k,v in report['cases'].items()},
                      'ratios':report['ratios'],'sponzaShadow':report.get('sponzaShadow')},indent=2))
    return report,images

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path);parser.add_argument('--partial',action='store_true')
    args=parser.parse_args();check(args.directory,args.partial)
