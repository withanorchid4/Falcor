"""Offline checks/figures for the native temporal-neighbor reuse switch."""
from pathlib import Path
import argparse,json
import numpy as np
Y=np.array([.2126,.7152,.0722])
def check(directory):
    directory=Path(directory);root=Path(__file__).resolve().parents[2]
    assert not (directory/'failure.txt').exists()
    data=json.loads((directory/'complete.json').read_text());rows=data['records'];assert len(rows)==9
    reference=root/'build/worldcache-fg-pt-brightness-01'
    result={'additionalPTSeconds':0,'views':[]}
    def timing(row,stage):
        values=[]
        for name in row['timingFiles']:
            capture=json.loads((directory/name).read_text());assert capture['frame_count']==256
            events=[e for name,e in capture['events'].items() if name.endswith(stage+'gpu_time')]
            assert len(events)==1,(stage,len(events))
            values.append(events[0]['stats']['mean'])
        return {'medianMs':float(np.median(values)),'captureMeansMs':values}
    for name in ('atrium','reverse','indirect-wall'):
        a=next(r for r in rows if r['view']==name and r['permutations'] and r['AO'])
        b=next(r for r in rows if r['view']==name and not r['permutations'] and r['AO'])
        c=next(r for r in rows if r['view']==name and not r['permutations'] and not r['AO'])
        for r in (a,b,c):
            assert r['stats']['kajiyaRTDGITemporalPermutations']==r['permutations']
            assert r['stats']['cacheResourceStats']['backend']=='WorldCache'
            assert r['stats']['gatherLightingMode']=='CommonCache'
            if name=='indirect-wall':assert r['liveToggleChecked']
            maps=np.load(directory/(name+'-permutations%d-ao%d.npz'%(r['permutations'],r['AO'])))
            assert all(np.isfinite(maps[k]).all() for k in maps.files)
        row={'view':name,'nativeAOOn':a,'centerHistoryAOOn':b,'centerHistoryAOOff':c,
             'meanGainAOOn':b['indirectMean']/a['indirectMean']-1,
             'temporalDifferenceRatioAOOn':b['rgbTemporalDifferenceRMS']/a['rgbTemporalDifferenceRMS'],
             'brightnessNormalizedTemporalDifferenceRatioAOOn':(b['rgbTemporalDifferenceRMS']/b['indirectMean'])/(a['rgbTemporalDifferenceRMS']/a['indirectMean'])}
        for label,r in (('native',a),('center',b)):
            row[label+'TemporalTiming']=timing(r,'/KajiyaRTDGITemporal/')
            row[label+'GITiming']=timing(r,'/GI/')
        result['views'].append(row)
    # Reference and both methods use identical exposure within each row.
    from PIL import Image,ImageDraw,ImageFont
    try:font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',20)
    except OSError:font=ImageFont.load_default()
    canvas=Image.new('RGB',(1920,80+3*420),(22,22,22));draw=ImageDraw.Draw(canvas)
    for col,label in enumerate(('PT','RTDGI native + AO','RTDGI center history + AO')):draw.text((col*640+12,20),label,font=font,fill='white')
    for index,row in enumerate(result['views']):
        name=row['view'];data=dict(np.load(reference/('comparison-'+name+'.npz')))
        fg=np.load(reference/(name+'-KajiyaRTDGI.npz'));primary=fg['color']-fg['indirect']
        images=[data['PT']]+[np.load(directory/(name+'-permutations%d-ao1.npz'%flag))['indirect']+primary for flag in (1,0)]
        exposure=80 if name=='indirect-wall' else 4;top=80+420*index
        for col,raw in enumerate(images):
            rgb=np.maximum(raw,0)*exposure;rgb=(rgb/(1+rgb))**(1/2.2)
            canvas.paste(Image.fromarray(np.round(rgb*255).astype(np.uint8)),(col*640,top))
            draw.text((col*640+12,top+365),name+' | exposure x%d'%exposure,font=font,fill='white')
    canvas.save(directory/'comparison.png')
    (directory/'checked.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({'views':[{'view':r['view'],'nativeOverPT':r['nativeAOOn']['indirectOverPT'],
        'centerOverPT':r['centerHistoryAOOn']['indirectOverPT'],'noiseRatio':r['temporalDifferenceRatioAOOn'],
        'normalizedNoiseRatio':r['brightnessNormalizedTemporalDifferenceRatioAOOn'],
        'temporalTimingNative':r['nativeTemporalTiming'],'temporalTimingCenter':r['centerTemporalTiming']} for r in result['views']]},indent=2))
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);check(p.parse_args().directory)
