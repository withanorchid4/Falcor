"""Build a local, image-first HTML AO comparison from matched captures."""
from pathlib import Path
import argparse,json,html,hashlib
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
TAGS=('rtdgi-off','rtdgi-on','lumen-off','lumen-on')
LABELS={'rtdgi':'Kajiya RTDGI','lumen':'Lumen Screen Probe Gather'}

def display(rgb,exposure):
    x=np.maximum(rgb.astype(np.float64)*exposure,0)
    x=x/(1+x)
    x=np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)
    return Image.fromarray(np.uint8(np.clip(x,0,1)*255))

def build(capture,output):
    jobs=json.loads((capture/'jobs.json').read_text(encoding='utf-8'))
    notes=json.loads((capture/'observations.json').read_text(encoding='utf-8'))
    assets=output.parent/'images/ao-visual-20261214';assets.mkdir(parents=True,exist_ok=True)
    sections=[];nav=[];checks=[]
    for index,job in enumerate(jobs,1):
        key=job['id'];folder=capture/key
        manifest=json.loads((folder/'complete.json').read_text(encoding='utf-8'))
        assert manifest['backend']=='LumenWorldCache' and manifest['hitLighting']=='CommonCache'
        assert manifest['newPTSeconds']==0 and len(manifest['records'])==4
        for record in manifest['records']:
            assert not record['properties']['updateEnabled']
            assert record['properties']['gatherLightingMode']=='CommonCache'
            active='kajiyaRTDGIAO' if record['mode']=='KajiyaRTDGI' else 'lumenScreenProbeAO'
            assert record['properties'][active]==record['ao']
            assert record['properties']['worldCache']
            assert record['stats']['worldCacheUpdates']==manifest['frozenCacheUpdates']
        note=notes[key];roi=note['roi'];rect=(roi[0],roi[1],roi[0]+roi[2],roi[1]+roi[3])
        full=[];crops=[]
        for tag in TAGS:
            data=np.load(folder/(tag+'.npz'))
            assert np.isfinite(data['color']).all() and np.isfinite(data['indirect']).all()
            algorithm,state=tag.split('-');label=LABELS[algorithm]+' · AO '+('开启' if state=='on' else '关闭')
            prefix='images/ao-visual-20261214/'+key+'-'+tag
            for layer,exposure in [('color',note['exposure']),('indirect',note['indirect_exposure'])]:
                image=display(data[layer],exposure)
                image.save(assets/(key+'-'+tag+'-'+layer+'.png'),optimize=True)
                image.crop(rect).save(assets/(key+'-'+tag+'-'+layer+'-crop.png'),optimize=True)
            if state=='on':
                ao=data['ao'];assert ao.shape==(720,1280) and np.isfinite(ao).all()
                image=Image.fromarray(np.uint8(np.clip(ao,0,1)*255)).convert('RGB')
                image.save(assets/(key+'-'+tag+'-ao.png'),optimize=True)
                image.crop(rect).save(assets/(key+'-'+tag+'-ao-crop.png'),optimize=True)
            for kind,destination in [('main',full),('crop',crops)]:
                suffix='-crop' if kind=='crop' else ''
                destination.append(f'<figure class="shot" data-state="{state}" data-algorithm="{algorithm}"><figcaption><span class="dot {algorithm}"></span>{html.escape(label)}</figcaption><button class="image-button" aria-label="放大：{html.escape(label)}"><img loading="lazy" decoding="async" data-prefix="{prefix}" data-suffix="{suffix}" src="{prefix}-color{suffix}.png" alt="{html.escape(job["title"]+"，"+label)}"></button></figure>')
        observations=''.join('<li>'+html.escape(text)+'</li>' for text in note['observations'])
        sections.append(f'''<section class="case" id="{key}">
          <div class="case-heading"><span class="case-index">{index:02d}</span><div><h2>{html.escape(job['title'])}</h2><p>{html.escape(note['focus'])}</p></div></div>
          <div class="image-grid main-grid">{''.join(full)}</div>
          <div class="detail-heading"><h3>局部放大 · {html.escape(note['crop_title'])}</h3><span>各图使用同一裁切位置</span></div>
          <div class="image-grid crop-grid">{''.join(crops)}</div>
          <div class="reading"><span class="reading-label">画面观察</span><ul>{observations}</ul></div>
        </section>''')
        nav.append(f'<a href="#{key}">{html.escape(job["title"])}</a>')
        checks.append({'view':key,'camera':manifest['camera'],'cacheUpdates':manifest['frozenCacheUpdates'],
                       'exposure':note['exposure'],'indirectExposure':note['indirect_exposure'],'crop':roi})
    template=Path(__file__).with_name('ao_visual_report_template.html').read_text(encoding='utf-8')
    page=template.replace('__SECTIONS__','\n'.join(sections)).replace('__NAV__',''.join(nav))
    output.write_text(page,encoding='utf-8')
    (capture/'report-checked.json').write_text(json.dumps({'views':checks,'images':len(list(assets.glob('*.png'))),
        'noPT':True,'html':str(output),'htmlSha256':hashlib.sha256(page.encode()).hexdigest()},ensure_ascii=False,indent=2),encoding='utf-8')
    print(output)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'docs/RTDGI-Lumen-AO-Comparison.html')
    args=parser.parse_args();build(args.capture,args.output)
