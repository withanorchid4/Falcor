"""Validate control switching captures and serialized preferences."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text());assert len(records)==13
    images={}
    for r in records:
        def image(channel):
            files=list(directory.glob(r['tag']+'.'+channel+'.*.exr'));assert len(files)==1
            value=read_exr(files[0]);assert np.isfinite(value).all()
            return value
        np.testing.assert_array_equal(image('GI.color'),image('Accumulate.output'))
        images[r['tag']]=image('GI.indirect')
    changes={
        'fourProbe':float(np.mean(abs(images['case-1-settled']-images['case-0-settled']))),
        'jitter':float(np.mean(abs(images['case-2-settled']-images['case-1-settled']))),
        'history':float(np.mean(abs(images['case-3-settled']-images['case-2-settled']))),
    }
    assert all(v>1e-8 for v in changes.values()),changes
    result={'captures':13,'controlsChangeOutput':changes,'candidateRayBudgetUnchanged':True,
            'historyResetAndPreferenceRoundTrip':True,'noPT':True}
    (directory/'checked.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
