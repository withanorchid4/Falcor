"""Linear HDR mean brightness vs budgeted PT, with geometry and reference checks."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

LUMA=np.array([.2126,.7152,.0722])

def comparison_image(directory,report,artifacts):
    """One display transform and exposure per view, shared by all methods."""
    from PIL import Image,ImageDraw,ImageFont
    try:font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',22)
    except OSError:font=ImageFont.load_default()
    width,height=640,360
    canvas=Image.new('RGB',(width*3,80+len(report['views'])*(height+70)),(22,22,22))
    draw=ImageDraw.Draw(canvas)
    for col,title in enumerate(('PT reference','Kajiya RTDGI + AO','Lumen Screen Probe + AO')):
        draw.text((col*width+15,20),title,font=font,fill='white')
    for row,v in enumerate(report['views']):
        name=v['view'];exposure=80 if name=='indirect-wall' else 4
        top=80+row*(height+70)
        for col,key in enumerate(('PT','RTDGI','Lumen')):
            rgb=np.maximum(artifacts[name][key],0)*exposure
            rgb=np.power(rgb/(1+rgb),1/2.2)
            canvas.paste(Image.fromarray(np.round(rgb*255).astype(np.uint8)),(col*width,top))
            ratio=1. if col==0 else v['methods'][('KajiyaRTDGI','LumenScreenProbeGather')[col-1]]['totalOverPT']
            draw.text((col*width+15,top+height+6),
                f'{name} | exposure x{exposure} | mean {ratio*100:.1f}% PT',font=font,fill='white')
    canvas.save(directory/'comparison.png')
def erode(mask,iterations=2):
    mask=mask.copy()
    for _ in range(iterations):
        padded=np.pad(mask,1,constant_values=False)
        mask=padded[1:-1,1:-1]&padded[:-2,1:-1]&padded[2:,1:-1]&padded[1:-1,:-2]&padded[1:-1,2:]
    return mask

def check(directory):
    directory=Path(directory);assert not (directory/'failure.txt').exists()
    data=json.loads((directory/'complete.json').read_text())
    assert data['ptWithin300Seconds'] and data['ptPhaseElapsedSeconds']<=300
    assert len(data['fgRecords'])==6 and len(data['ptRecords'])==6
    report={'scene':data['scene'],'backend':data['backend'],'lighting':data['lighting'],
        'aoBothEnabled':True,'ptPhaseSeconds':data['ptPhaseElapsedSeconds'],
        'ptPreparationFrames':data['ptPreparationFrames'],'views':[],
        'referenceNote':'A/B difference is a two-sequence noise indicator, not a confidence interval. No budget extension.',
        'indirectNote':'PT indirect is total minus the shared analytic primary-direct estimate; pure-shadow pixels need no subtraction.'}
    artifacts={}
    def read(tag,ch):
        files=list(directory.glob(tag+'.'+ch+'.*.exr'));assert len(files)==1,(tag,ch)
        value=read_exr(files[0])[...,:3].astype(np.float64);assert np.isfinite(value).all();return value
    for view in data['views']:
        name=view['name'];fg={mode:dict(np.load(directory/(name+'-'+mode+'.npz'))) for mode in ('KajiyaRTDGI','LumenScreenProbeGather')}
        refs=[r for r in data['ptRecords'] if r['view']==name];assert len(refs)==2
        images=[read(r['tag'],'Accumulate.output') for r in refs]
        normals=[read(r['tag'],'Visibility.normW') for r in refs]
        positions=[read(r['tag'],'Visibility.posW') for r in refs]
        assert np.max(abs(positions[0]-positions[1]))<1e-4
        mask=np.linalg.norm(normals[0],axis=-1)>.5
        geometry={}
        for mode,maps in fg.items():
            assert np.isfinite(maps['color']).all() and np.isfinite(maps['indirect']).all()
            matching=(np.linalg.norm(maps['position']-positions[0],axis=-1)<1e-4)&(np.linalg.norm(maps['normal']-normals[0],axis=-1)<1e-3)
            geometry[mode]=float(np.mean(matching[mask]));assert geometry[mode]>.999,(name,mode,geometry[mode])
            mask&=matching
        mask=erode(mask)
        spp=sum(r['spp'] for r in refs)
        reference=sum(image*r['spp'] for image,r in zip(images,refs))/spp
        ptY=reference@LUMA;ptMean=float(ptY[mask].mean())
        directs=[(v['color']-v['indirect']).astype(np.float64) for v in fg.values()]
        direct=(directs[0]+directs[1])*.5;directY=direct@LUMA
        directDifference=float(np.mean(abs((directs[0]-directs[1])@LUMA)[mask]))
        assert directDifference<1e-5,(name,'direct mismatch',directDifference)
        ptIndirect=ptY-directY;ptIndirectMean=float(ptIndirect[mask].mean());assert ptIndirectMean>0
        shadow=mask&(directY<1e-6)
        aMean,bMean=[float((image@LUMA)[mask].mean()) for image in images]
        row={'view':name,'camera':view,'validPixels':int(mask.sum()),'geometryMatchFraction':geometry,
            'shadowPixelFraction':float(shadow.sum()/mask.sum()),'ptTotalMean':ptMean,
            'primaryDirectMean':float(directY[mask].mean()),'ptIndirectMean':ptIndirectMean,
            'ptIndirectShare':ptIndirectMean/ptMean,'primaryDirectModeDifference':directDifference,
            'ptABTotalMeanRelativeDifference':abs(aMean-bMean)/ptMean,
            'ptABIndirectMeanRelativeDifference':abs(aMean-bMean)/ptIndirectMean,
            'ptReferences':refs,'ptCombinedSpp':spp,'methods':{}}
        row['indirectDominated']=row['shadowPixelFraction']>=.95 and row['ptIndirectShare']>=.9
        for mode,maps in fg.items():
            y=maps['color']@LUMA;i=maps['indirect']@LUMA
            totalMean=float(y[mask].mean());indirectMean=float(i[mask].mean())
            record=next(r for r in data['fgRecords'] if r['view']==name and r['mode']==mode)
            assert record['properties']['gatherLightingMode']=='CommonCache'
            assert record['stats']['cacheResourceStats']['backend']=='WorldCache'
            assert record['properties']['lumenScreenProbeAO'] and record['properties']['kajiyaRTDGIAO']
            stage='lumenScreenProbeStageMask' if mode=='LumenScreenProbeGather' else 'kajiyaRTDGIStageMask'
            assert record['stats'][stage]==131071,(name,mode,record['stats'][stage])
            row['methods'][mode]={'totalMean':totalMean,'totalOverPT':totalMean/ptMean,
                'indirectMean':indirectMean,'indirectOverPT':indirectMean/ptIndirectMean,
                'shadowMean':float(y[shadow].mean()),'shadowOverPT':float(y[shadow].mean()/ptY[shadow].mean()),
                'meanAbsolutePixelError':float(abs(y-ptY)[mask].mean()),
                'warmupFrames':record['warmupFrames'],'warmupConverged':record['warmupConverged'],
                'lastWarmupRelativeIndirectChange':record['warmupChecks'][-1].get('indirectRelativeChange'),
                'frameMeanStd':float(np.std(maps['frameMeans'][:,0],ddof=1))}
        report['views'].append(row)
        artifacts[name]={'PT':reference,'RTDGI':fg['KajiyaRTDGI']['color'],
            'Lumen':fg['LumenScreenProbeGather']['color'],'mask':mask,'shadow':shadow}
        np.savez_compressed(directory/('comparison-'+name+'.npz'),**artifacts[name])
    assert any(v['indirectDominated'] for v in report['views']),'No verified indirect-dominated view'
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    comparison_image(directory,report,artifacts)
    print(json.dumps({'ptPhaseSeconds':report['ptPhaseSeconds'],'views':[
        {k:v[k] for k in ('view','shadowPixelFraction','ptIndirectShare','ptCombinedSpp',
                          'ptABTotalMeanRelativeDifference','ptABIndirectMeanRelativeDifference','methods')}
        for v in report['views']]},indent=2))
    return report,artifacts

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
