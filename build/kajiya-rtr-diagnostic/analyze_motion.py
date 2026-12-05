"""Offline selected-frame motion review; no claim of motion-compensated error."""
import sys,json,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'report-python'))
import numpy as np
from PIL import Image,ImageDraw
from analyze_noise import display,LUMA,ROIS,plt

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',default=str(ROOT/'validation-final-motion'));parser.add_argument('--output',default=str(ROOT/'noise-analysis/final-motion'));args=parser.parse_args()
    src=Path(args.input);out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    with np.load(src/'frames.npz') as z:data={k:z[k] for k in z.files}
    ids=sorted(int(k.split('_')[-1]) for k in data if k.startswith('color_'))
    black=[i for i in ids if not np.any(data[f'color_{i}']>0)]
    metrics={'blackColorFrames':black,'validStationaryReference':bool(np.any(data['color_223']>0))}
    for c,ev in [('color',0),('specular',3)]:
        sheet=Image.new('RGB',(3*640,((len(ids)+2)//3)*386),(235,235,235));draw=ImageDraw.Draw(sheet)
        for j,i in enumerate(ids):
            img=Image.fromarray((display(data[f'{c}_{i}'],ev)*255+.5).astype(np.uint8))
            img.save(out/f'{c}-frame{i:03d}-EV{ev:+d}-full.png')
            x=(j%3)*640;y=(j//3)*386
            sheet.paste(img.resize((640,360),Image.Resampling.LANCZOS),(x,y+26));draw.text((x+6,y+6),f'frame {i}, EV{ev:+d}',fill='black')
        sheet.save(out/f'{c}-selected-frames-contact.png')
        ref=data[f'{c}_223']@LUMA
        metrics[c]={}
        for i in [0,127,143,159,191,223]:
            if not metrics['validStationaryReference']:
                metrics[c][str(i)]={'invalidReference':'frame223 all-black; numerical differences cannot establish recovery or lack of ghosting'}
                continue
            diff=(data[f'{c}_{i}']@LUMA)-ref
            metrics[c][str(i)]={'meanSignedLuminanceDifference':float(diff.mean()),'absoluteLuminanceMAE':float(np.abs(diff).mean()),'luminanceRMSE':float(np.sqrt((diff.astype(np.float64)**2).mean())),'absoluteDifferenceP95':float(np.quantile(np.abs(diff),.95))}
        for roi,(x0,y0,x1,y1) in ROIS.items():
            crops=[display(data[f'{c}_{i}'][y0:y1,x0:x1],ev) for i in [0,127,143,159,223]]
            Image.fromarray((np.concatenate(crops,axis=1)*255+.5).astype(np.uint8)).save(out/f'{c}-{roi}-frames0_127_143_159_223-100pct.png')
        if metrics['validStationaryReference']:
            fig,axes=plt.subplots(2,4,figsize=(25.6,14.4),dpi=100)
            for j,i in enumerate([127,143,159,191]):
                axes[0,j].imshow(display(data[f'{c}_{i}'],ev));axes[0,j].set_title(f'Frame {i}, EV{ev:+d}')
                diff=data[f'{c}_{i}']@LUMA-ref
                im=axes[1,j].imshow(diff,cmap='RdBu_r',vmin=-.02,vmax=.02);axes[1,j].set_title(f'Frame {i} - stationary frame223 (not PT)')
            for ax in axes.flat:ax.set_axis_off()
            fig.colorbar(im,ax=axes[1,:].tolist(),shrink=.5,label='Signed scene-linear luminance difference [-.02,.02]')
            fig.savefig(out/f'{c}-endpoint-differences.png',bbox_inches='tight');plt.close(fig)
    metrics['limitations']='Frame223 is a finite-sample stationary diagnostic reference, not PT. Frames0,127,143,159,191,223 share camera pose; no posW/depth/flow was saved to align moving frames. Selected snapshots cannot rule out short transient ghosting between snapshots.'
    (out/'endpoint-differences.json').write_text(json.dumps(metrics,indent=2),encoding='utf-8')
    print(json.dumps({'output':str(out),'frames':ids,'endpointDifferences':metrics},indent=2))

if __name__=='__main__':main()
