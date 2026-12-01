"""Summarize GPU ABBA windows and finite HDR differences (not truth-based error)."""
from pathlib import Path
import argparse,json,statistics,sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'build/final-gather-python'))
import numpy as np
import OpenEXR
from PIL import Image

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('output',type=Path); a=ap.parse_args(); out=a.output
    runs=json.loads((out/'summary.json').read_text()); result={'modes':{}}
    properties=[]
    for run in runs:
        p=json.loads((Path(run['directory'])/'complete.json').read_text())['properties']
        p.pop('wrcFastPath'); properties.append(p)
    assert all(p == properties[0] for p in properties), 'Unexpected A/B rendering property difference'
    result['shared_properties']=properties[0]
    result['measurement_notes']={'timing':'mean of independent-window medians after discarding four records',
        'quality':'A/B accumulated HDR difference, not error against ground truth',
        'scope':'static headless render graph, no NRD, no presentation FPS measurement'}
    for mode in [False,True]:
        selected=[r for r in runs if r['fast']==mode]
        result['modes']['fast' if mode else 'baseline']={k:{'ms':statistics.mean(r['gpu_ms'][k] for r in selected),
             'windows':[r['gpu_ms'][k] for r in selected]} for k in selected[0]['gpu_ms']}
    def read(d):
        im=OpenEXR.File(str(next((out/d).glob('quality.Accumulate.output.*.exr')))).channels()['RGB'].pixels.astype(np.float32)
        assert np.isfinite(im).all(); return im
    x,y=read('0-baseline'),read('1-fast')
    result['quality']={'finite':True,'relative_rgb_rmse_percent':float(100*np.sqrt(np.mean((y.astype(float)-x)**2)/max(np.mean(x.astype(float)**2),1e-30))),
        'mean_change_percent':float(100*(y.mean()/x.mean()-1)), 'max_abs_difference':float(np.max(np.abs(y-x)))}
    exposure=1/max(float(np.quantile(x,.99)),1e-6)
    def display(im):
        z=np.maximum(im*exposure,0); z=np.clip(z*(2.51*z+.03)/(z*(2.43*z+.59)+.14),0,1)
        return (np.power(z,1/2.2)*255+.5).astype(np.uint8)
    Image.fromarray(display(x)).save(out/'baseline.png'); Image.fromarray(display(y)).save(out/'fast.png')
    (out/'comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    for k,v in result['modes']['baseline'].items():
        if any(k.endswith(n+'/gpu_time') for n in ['execute()','ProbeUpdate','WRCTrace','WRCBuild','WRCGather','WRCShade','SDKUpdate']):
            b=result['modes']['fast'][k]['ms']; print(k, v['ms'],b,100*(b/v['ms']-1))
    print(json.dumps(result['quality'],indent=2))
if __name__=='__main__': main()
