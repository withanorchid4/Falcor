"""Offline, fixed-exposure noise comparison; no GPU or implementation changes."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'report-python'))
import argparse, json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

LUMA = np.array([.2126, .7152, .0722], np.float32)
CHANNELS = ['color', 'gatherSpecular', 'gatherDiffuse', 'indirect', 'unfilteredColor']
ROIS = {'A_roof_spike': (400, 0, 640, 180), 'B_middle_detail': (320, 300, 640, 540), 'C_floor_reflection': (720, 460, 960, 640)}

def load(path):
    path = Path(path)
    if path.is_file(): path = path.parent
    with np.load(path / 'frames.npz') as z: data = {k: z[k] for k in z.files}
    meta=path / 'complete.json'
    return data, json.loads(meta.read_text(encoding='utf-8')) if meta.exists() else {'incompleteCapture':True,'failure':(path/'failure.txt').read_text(encoding='utf-8') if (path/'failure.txt').exists() else 'Missing complete.json'}

def display(rgb, ev=0):
    v = np.maximum(rgb * (2. ** ev), 0)
    return np.clip(v / (1 + v), 0, 1) ** (1 / 2.2)

def metrics(data, mask):
    out = {}
    for c in CHANNELS:
        rgb, s = data[c + '_mean'], data[c + '_std']
        lum = rgb @ LUMA
        vals = s[mask].astype(np.float64)
        order = np.sort(vals * vals)
        total = float(order.sum())
        index = np.unravel_index(np.argmax(np.where(mask, s, -1)), s.shape)
        y, x = (int(a) for a in index)
        bright = mask & (lum >= .01)
        out[c] = {'meanLuminance': float(lum[mask].mean()), 'absoluteTemporalRMS': float(np.sqrt(np.mean(vals * vals))), 'meanTemporalStd': float(vals.mean()),
          'stdQuantiles_p50_p90_p95_p99_p999_max': np.quantile(vals, [.5,.9,.95,.99,.999,1]).tolist(),
          'brightPixelsLuminanceFloor': .01, 'brightPixelCount': int(bright.sum()), 'brightAbsoluteRMS': float(np.sqrt(np.mean(s[bright].astype(np.float64)**2))) if bright.any() else None,
          'top1PercentVarianceFraction': float(order[-max(1,int(len(order)*.01)):].sum()/total) if total else 0,
          'largestPixelVarianceFraction': float(order[-1]/total) if total else 0,
          'maxStdPixel': {'x':x,'y':y,'std':float(s[y,x]),'position':data['position'][y,x].tolist(),
             'meanRGB':rgb[y,x].tolist(),'firstRGB':data[c+'_first'][y,x].tolist(),'lastRGB':data[c+'_last'][y,x].tolist()},
          'finite': bool(all(np.isfinite(data[c+'_'+k]).all() for k in ['mean','std','first','last']))}
    return out

def annotate(ax):
    for k,(x0,y0,x1,y1) in ROIS.items():
        ax.add_patch(Rectangle((x0,y0),x1-x0,y1-y0,fill=False,edgecolor='cyan',linewidth=.7))
        ax.text(x0+3,y0+13,k[0],color='cyan',fontsize=9)
    ax.plot([507],[23],'+',color='red',markersize=6,markeredgewidth=.8)

def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline',required=True);p.add_argument('--candidate');p.add_argument('--output',required=True)
    a=p.parse_args();out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    b,bmeta=load(a.baseline);datasets=[('Baseline',b)]
    mask=b['geometryMask'].astype(bool)
    result={'baselineMetadata':bmeta,'fixedROIs':ROIS,'displayMapping':'Reinhard followed by gamma 1/2.2, EV0 color / EV+3 reflection; fixed across all versions','baseline':metrics(b,mask)}
    if a.candidate:
        f,fmeta=load(a.candidate);datasets.append(('Candidate',f))
        keys=['linearSH','projectionJitter','externalTAA','motionBlur','warmupFrames','samples','reuseDiffuse','reuseDiffuseRays']
        result['configurationDifferences']={k:{'baseline':bmeta.get(k),'candidate':fmeta.get(k)} for k in keys if bmeta.get(k)!=fmeta.get(k)}
        common=mask & f['geometryMask'].astype(bool) & (np.linalg.norm(b['position']-f['position'],axis=-1)<.001)
        result.update(candidateMetadata=fmeta,commonPixels=int(common.sum()),baselinePixels=int(mask.sum()),candidate=metrics(f,common))
        result['baselineCommonMask']=metrics(b,common)
        result['meanDifferences']={c:{'meanSignedLuminance':float(((f[c+'_mean']-b[c+'_mean'])@LUMA)[common].mean()),'meanAbsoluteLuminance':float(np.abs(((f[c+'_mean']-b[c+'_mean'])@LUMA)[common]).mean())} for c in CHANNELS}
    # Overview preserves the entire 1280x720 image in each column.
    for c,label,ev in [('color','Complete lighting',0),('gatherSpecular','Reflection only',3),('gatherDiffuse','Diffuse indirect',3)]:
        cols=len(datasets)+(1 if a.candidate else 0)
        fig,axes=plt.subplots(2,cols,figsize=(12.8*cols,14.4),dpi=100,squeeze=False)
        for j,(name,d) in enumerate(datasets):
            axes[0,j].imshow(display(d[c+'_mean'],ev));axes[0,j].set_title(f'{name}: {label}, captured-frame mean, EV{ev:+d}');annotate(axes[0,j])
            im=axes[1,j].imshow(d[c+'_std'],cmap='inferno',vmin=0,vmax=.02);axes[1,j].set_title(f'{name}: temporal luminance std, fixed scale 0..0.02; max {d[c+"_std"].max():.5g}');annotate(axes[1,j])
        if a.candidate:
            diff=(f[c+'_mean']-b[c+'_mean'])@LUMA
            imd=axes[0,-1].imshow(diff,cmap='RdBu_r',vmin=-.03,vmax=.03);axes[0,-1].set_title('Candidate - baseline, signed linear luminance [-.03,.03]');fig.colorbar(imd,ax=axes[0,-1],shrink=.6)
            diffs=f[c+'_std']-b[c+'_std'];ims=axes[1,-1].imshow(diffs,cmap='RdBu_r',vmin=-.01,vmax=.01);axes[1,-1].set_title('Candidate - baseline temporal std [-.01,.01]');fig.colorbar(ims,ax=axes[1,-1],shrink=.6)
        for ax in axes.flat: ax.set_axis_off()
        fig.colorbar(im,ax=axes[1,:len(datasets)].tolist(),shrink=.5,label='Scene-linear luminance std (values above .02 saturate)')
        fig.savefig(out/f'{c}-overview.png',bbox_inches='tight');plt.close(fig)
    # Export independent unscaled crops: 1 original data pixel = 1 PNG pixel.
    from PIL import Image
    for name,d in datasets:
        for key,ev in [('peak_color',0),('peak_specular',3)]:
            if key in d:Image.fromarray((display(d[key],ev)*255+.5).astype(np.uint8)).save(out/f'{name.lower()}-{key}-EV{ev:+d}.png')
        for roi,(x0,y0,x1,y1) in ROIS.items():
            for c,ev in [('color',0),('gatherSpecular',3)]:
                panels=[display(d[c+'_'+k][y0:y1,x0:x1],ev) for k in ['first','last','mean']]
                img=np.concatenate(panels,axis=1)
                Image.fromarray((img*255+.5).astype(np.uint8)).save(out/f'{name.lower()}-{roi}-{c}-first_last_mean-100pct.png')
    result['roiMetrics']={}
    for name,d in datasets:
        result['roiMetrics'][name]={}
        for roi,(x0,y0,x1,y1) in ROIS.items():
            rmask=np.zeros_like(mask);rmask[y0:y1,x0:x1]=mask[y0:y1,x0:x1]
            result['roiMetrics'][name][roi]=metrics(d,rmask)
    (out/'metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    lines=['# RTR fixed-exposure noise analysis','','All RMS and std values are absolute scene-linear luminance. No per-image exposure normalization.','ROIs were selected from baseline and are fixed for candidate comparison.','Crops are first | last | mean; 100% pixel scale.','Mean/std/first/last capture cannot identify the transient maximum frame.','']
    if result.get('configurationDifferences'):lines += ['WARNING: capture configuration differs; metrics are descriptive and do not establish a controlled before/after comparison.',json.dumps(result['configurationDifferences']),'']
    for name in ['baseline','candidate']:
        if name not in result:continue
        lines += [f'## {name}','', '| Channel | Mean luminance | Temporal RMS | Mean std | p99 std | Maximum std | Top 1% variance |','|---|---:|---:|---:|---:|---:|---:|']
        for c,m in result[name].items():lines.append(f'| {c} | {m["meanLuminance"]:.7g} | {m["absoluteTemporalRMS"]:.7g} | {m["meanTemporalStd"]:.7g} | {m["stdQuantiles_p50_p90_p95_p99_p999_max"][3]:.7g} | {m["stdQuantiles_p50_p90_p95_p99_p999_max"][-1]:.7g} | {m["top1PercentVarianceFraction"]:.2%} |')
        lines.append('')
    (out/'analysis.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps({'output':str(out),'baselineSpecularMax':result['baseline']['gatherSpecular']['maxStdPixel']},indent=2))

if __name__=='__main__':main()
