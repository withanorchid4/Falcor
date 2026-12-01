"""Validate raw smoke outputs; no quality ranking from invalid/black placeholders."""
from pathlib import Path
import argparse,json,sys
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'build/final-gather-python'))
import OpenEXR,numpy as np
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
assert (D/'complete.json').exists() and not (D/'failure.txt').exists()
def read(frame,channel):
    f=next(D.glob(f'frame-{frame}.Experiment.{channel}.*.exr'));channels=OpenEXR.File(str(f)).channels();im=channels['RGB'].pixels
    assert np.isfinite(im).all(),(frame,channel)
    return im
report={}
for frame in [1,16,64]:
    wc,sharc,v=[read(frame,k) for k in ['worldcache','sharc','validity']]
    surface=v[:,:,2]>.5;wm=v[:,:,0]>.5;sm=v[:,:,1]>.5;both=surface&wm&sm
    assert surface.any() and both.any()
    assert np.all(wc[~wm]==0) and np.all(sharc[~sm]==0),'Invalid query placeholder must be explicitly zero'
    report[str(frame)]={'surface_samples':int(surface.sum()),'wc_coverage':float(wm[surface].mean()),'sharc_coverage':float(sm[surface].mean()),'common_valid_samples':int(both.sum()),'pair_mse_common_valid':float(np.mean((wc[both].astype(float)-sharc[both])**2))}
report['note']='Pair difference is NOT error vs reference and does not rank quality.'
(D/'validation.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
