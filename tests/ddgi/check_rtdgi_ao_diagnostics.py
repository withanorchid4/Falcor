"""Check AO signal and record its lighting effect without assuming monotonic GI."""
from pathlib import Path
import argparse,json
import numpy as np


def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text())
    scenes=sorted({r['scene'] for r in records})
    mode=records[0].get('mode','KajiyaRTDGI')
    results={}
    luma=np.array([.2126,.7152,.0722])
    for scene in scenes:
        on=np.load(directory/(scene+'-on.npz'))
        off=np.load(directory/(scene+'-off.npz'))
        for values in (on,off):
            assert all(np.isfinite(values[key]).all() for key in values.files)
        mask=on['depth']>0
        assert np.array_equal(mask,off['depth']>0)
        ao=on['ao'].reshape(mask.shape)
        assert ao[mask].min()>=0 and ao[mask].max()<=1.001
        a=on['indirect'][...,:3]@luma;b=off['indirect'][...,:3]@luma
        ca=on['color'][...,:3]@luma;cb=off['color'][...,:3]@luma
        result={'visibilityMean':float(ao[mask].mean()),
                'visibilityPercentiles':np.percentile(ao[mask],[0,5,50,95,100]).tolist(),
                'fractionVisibilityBelow075':float(np.mean(ao[mask]<.75)),
                'indirectMeanOn':float(a[mask].mean()),'indirectMeanOff':float(b[mask].mean()),
                'indirectRelativeChange':float(a[mask].mean()/b[mask].mean()-1),
                'totalRelativeChange':float(ca[mask].mean()/cb[mask].mean()-1)}
        if mode=='KajiyaRTDGI':
            result['nearFarMeanOn']=on['nearFar'][...,:2][mask].mean(0).tolist()
            result['nearFarMeanOff']=off['nearFar'][...,:2][mask].mean(0).tolist()
        if scene=='plane':
            assert result['visibilityMean']>.9
            assert abs(result['indirectRelativeChange'])<.01
        if scene=='sponza':
            assert result['visibilityPercentiles'][0]<.5,'AO did not detect strong occlusion'
        results[scene]=result
    for record in records:
        assert record['stats']['gatherOcclusionRays']==0
    report={'mode':mode,'scenes':results,'noPT':True,
            'note':'FixedDepth lighting, 256 warmup and 24 averaged frames per setting. Static signal check, not a performance or PT accuracy comparison.'}
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
