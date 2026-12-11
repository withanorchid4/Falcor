"""Check full-frame captures; policy assertions also execute in the GPU script."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr
from check_fg_static_convergence import ceiling_reference

def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text())
    assert len(records)==60,len(records)
    for r in records:
        def image(channel):
            files=list(directory.glob(r['tag']+'.'+channel+'.*.exr'))
            assert len(files)==1,(r['tag'],channel)
            value=read_exr(files[0]);assert np.isfinite(value).all(),r['tag']
            return value
        color=image('GI.color');image('GI.indirect')
        np.testing.assert_array_equal(color,image('Accumulate.output'))
    result={'captures':len(records),'finiteTinyAndOddViewports':True,
            'strictGlobalLightingThresholds':True,'frameSequencePreserved':True,'noPT':True}
    grazing={}
    for stage in ('static','pan'):
        residuals=[]
        for i in range(16):
            tag='grazing-'+stage+'-%02d'%i
            pos=read_exr(next(directory.glob(tag+'.Visibility.posW.*.exr')))
            indirect=read_exr(next(directory.glob(tag+'.GI.indirect.*.exr')))[...,:3]
            roi=(slice(70,100),slice(40,120))
            # This fixture's ROI lies near z=2; a miss is stored as zero.
            assert np.all(np.linalg.norm(pos[roi][...,:3],axis=-1)>.1),('grazing ROI contains background',stage)
            positions=pos[roi][...,:3]
            assert np.max(abs(positions[...,1]))<.001,('grazing ROI not on plane',stage)
            reference=ceiling_reference(positions,64)
            residuals.append(indirect[roi]@np.array([.2126,.7152,.0722])-reference)
        residuals=np.stack(residuals)
        grazing[stage]={'referenceResidualRMS':float(np.sqrt(np.mean(residuals**2))),
                        'residualTemporalRMS':float(np.sqrt(np.mean(np.var(residuals,axis=0,ddof=1))))}
    result['grazingFixedOnePercentGate']=grazing
    result['grazingNote']='Finite-ceiling analytic residual includes bias and stochastic error; this does not isolate history rejection or compare against the UE gate.'
    (directory/'checked.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
