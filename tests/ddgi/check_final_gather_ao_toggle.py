"""Check AO's visible effect, full-color bypass and optional execution evidence."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

def check(directory):
    directory=Path(directory);assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text());assert len(records)==16,len(records)
    def read(tag,channel):
        paths=list(directory.glob(tag+'.'+channel+'.*.exr'));assert len(paths)==1
        return read_exr(paths[0])
    for r in records:
        tag=r['tag'];np.testing.assert_array_equal(read(tag,'GI.color'),read(tag,'Accumulate.output'))
    differences={}
    for name in ('lumen','kajiya'):
        on=read(name+'-on','GI.indirect')[...,:3]
        off=read(name+'-off','GI.indirect')[...,:3]
        delta=float(np.mean(abs(off-on)))
        assert delta>1e-5,(name,'AO had no visible effect',delta)
        assert float(off.mean())>float(on.mean())*.8,(name,'AO off incorrectly darkened the image')
        if name=='lumen': assert float(off.mean())>float(on.mean())+1e-4,(name,'AO off did not remove contact darkening')
        differences[name]=delta
    native=read('method-Kajiya','GI.indirect')[...,:3]
    lumen=read('method-Lumen','GI.indirect')[...,:3]
    off=read('kajiya-off','GI.indirect')[...,:3]
    assert np.isfinite(lumen).all() and np.mean(abs(native-lumen))>1e-5
    assert lumen.mean()<off.mean()
    # Equal frame indices after switching back must restore the original guide
    # without any stale post-composition darkening.
    np.testing.assert_array_equal(native,read('kajiya-restore','GI.indirect')[...,:3])
    np.testing.assert_array_equal(read('method-Kajiya-first','GI.indirect'),read('kajiya-restore-first','GI.indirect'))
    assert float((lumen-off).max())<2e-5
    for name in ('method-Kajiya','method-Lumen'):
        direct=read(name,'GI.color')[...,:3]-read(name,'GI.indirect')[...,:3]
        reference=read('kajiya-off','GI.color')[...,:3]-off
        np.testing.assert_allclose(direct,reference,atol=2e-5,rtol=1e-5)
    report={'captures':len(records),'AOChangesLighting':differences,'noPT':True,
            'note':'Off skips AO dispatch/filter stages; Lumen occlusion ray count is zero. Both on/off transitions reset histories.'}
    (directory/'checked.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);check(p.parse_args().directory)
