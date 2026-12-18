"""Sponza-only Markdown comparison, with PT physically between the two FGs."""
from pathlib import Path
import argparse,json
import numpy as np
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[2]

def font(size):
    return ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',size)

def display(rgb,exposure):
    x=np.maximum(rgb.astype(np.float64)*exposure,0);x=x/(1+x)
    x=np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055)
    return Image.fromarray(np.uint8(np.clip(x,0,1)*255))

def plate(images,pt,exposure,path,roi=None):
    prepared={key:display(value,exposure) for key,value in images.items()}
    reference=display(pt,exposure)
    if roi:
        rect=(roi[0],roi[1],roi[0]+roi[2],roi[1]+roi[3])
        width=640;height=round(width*roi[3]/roi[2]);gutter=110;header=65;label_font=font(27);row_font=font(24)
        prepared={key:image.crop(rect).resize((width,height),Image.Resampling.LANCZOS) for key,image in prepared.items()}
        reference=reference.crop(rect).resize((width,height),Image.Resampling.LANCZOS)
    else:
        width,height=1280,720;gutter=145;header=90;label_font=font(42);row_font=font(32)
    gap=12;pad=16
    canvas=Image.new('RGB',(gutter+3*width+2*gap+pad,header+2*height+gap+pad),'#f5f4f0')
    draw=ImageDraw.Draw(canvas)
    for col,name in enumerate(('Kajiya RTDGI','PT Reference','Lumen Screen Probe Gather')):
        x=gutter+col*(width+gap)
        if col==1:draw.rectangle((x-3,4,x+width+3,canvas.height-8),fill='#e8e2cf')
        box=draw.textbbox((0,0),name,font=label_font)
        draw.text((x+(width-(box[2]-box[0]))/2,16),name,font=label_font,fill='#27343b')
    for row,state in enumerate(('off','on')):
        y=header+row*(height+gap)
        draw.text((12,y+height/2-22),'AO关闭' if state=='off' else 'AO开启',font=row_font,fill='#33443d')
        for col,image in enumerate((prepared['rtdgi-'+state],reference,prepared['lumen-'+state])):
            canvas.paste(image,(gutter+col*(width+gap),y))
    # The same PT pixels are repeated in both rows, without AO postprocessing.
    x=gutter+width+gap
    assert canvas.crop((x,header,x+width,header+height)).tobytes()==canvas.crop((x,header+height+gap,x+width,header+2*height+gap)).tobytes()
    canvas.save(path,optimize=True)

def build(capture):
    jobs=json.loads((capture/'jobs.json').read_text(encoding='utf-8'))
    metadata=json.loads((capture/'pt-complete.json').read_text(encoding='utf-8'))
    assert metadata['withinBudget'] and metadata['totalWallSeconds']<=300
    assert len(jobs)==3 and len(metadata['records'])==3
    notes=json.loads((capture/'md-observations.json').read_text(encoding='utf-8'))
    assets=ROOT/'docs/images/ao-sponza-pt-20261214';assets.mkdir(parents=True,exist_ok=True)
    lines=['# Sponza：AO 开关与 PT Reference','',
        '[查看 RTDGI 内部切换 Kajiya AO 和 Lumen AO 的 PT 误差热力图](RTDGI-AO-Methods.md)','','场景使用 SponzaLambert，缓存后端为 LumenWorldCache，命中光照统一为 Shared cache lighting。同一视角固定缓存、相机、材质、光照与显示曝光。','',
        '**每张对照图从左到右为 Kajiya RTDGI、PT Reference、Lumen Screen Probe Gather；上行为 AO 关闭，下行为 AO 开启。** PT 不叠加 AO 后处理，同一份参考在上下两行重复展示。','',
        'FG 图像取历史稳定后的静态帧均值。PT 为有限采样参考，局部放大中可见的残余颗粒应结合参考自身的噪声观察。','']
    alignment=[]
    for index,job in enumerate(jobs,1):
        folder=Path(job.get('fg_directory',str(capture/job['id'])))
        fgmeta=json.loads((folder/'complete.json').read_text(encoding='utf-8'))
        assert fgmeta['resolution']==metadata['resolution']==[1280,720]
        assert fgmeta['backend']=='LumenWorldCache' and fgmeta['hitLighting']=='CommonCache'
        for record in fgmeta['records']:
            active='kajiyaRTDGIAO' if record['mode']=='KajiyaRTDGI' else 'lumenScreenProbeAO'
            assert record['properties'][active]==record['ao']
            assert not record['properties']['updateEnabled']
            assert record['stats']['worldCacheUpdates']==fgmeta['frozenCacheUpdates']
        data={key:np.load(folder/(key+'.npz'))['color'] for key in ('rtdgi-off','rtdgi-on','lumen-off','lumen-on')}
        pt=np.load(capture/(job['id']+'-pt.npz'))
        geometry=np.load(folder/'geometry.npz')
        error=float(np.max(np.abs(pt['position']-geometry['position'])))
        assert error<1e-4,(job['id'],'PT/FG geometry mismatch',error)
        assert np.isfinite(pt['color']).all() and all(np.isfinite(v).all() for v in data.values())
        alignment.append({'view':job['id'],'maxPositionError':error,'samePTInBothRows':True})
        plate(data,pt['color'],job['exposure'],assets/(job['id']+'-full.png'))
        plate(data,pt['color'],job['exposure'],assets/(job['id']+'-crop.png'),job['roi'])
        lines += ['## '+job['title'],'',
                  '![完整画面对照](images/ao-sponza-pt-20261214/'+job['id']+'-full.png)','',
                  '![同位置局部放大](images/ao-sponza-pt-20261214/'+job['id']+'-crop.png)','',
                  notes[job['id']],'']
    lines += ['## 观察小结','',notes['summary'],'',
              '## PT 参考记录','',
              '本轮三个视角共享 300 秒上限；每个视角分配最多 75 秒。PT 沿用 Falcor PathTracer：31 次表面反弹上限，RR 关闭，NEE/MIS 开启，无降噪。','',
              '| 视角 | 实际 spp | 渲染用时 | 随机种子区间 |','|---|---:|---:|---|']
    names={j['id']:j['title'] for j in jobs}
    for r in metadata['records']:
        lines.append(f"| {names[r['view']]} | {r['spp']} | {r['renderSeconds']:.2f} 秒 | {r['seedStart']}–{r['seedEnd']} |")
    lines += ['',f"PT 阶段总耗时 **{metadata['totalWallSeconds']:.2f} 秒**，包含加载、首帧编译/渲染、同步和保存。场景加载 {metadata['sceneLoadSeconds']:.2f} 秒，首帧编译与渲染合计 {metadata['firstShaderAndRenderFrameSeconds']:.2f} 秒，均已计入总预算。",'',
              '[完整参考配置与预算记录](images/ao-sponza-pt-20261214/reference-metadata.json)','']
    (assets/'reference-metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    target=ROOT/'docs/RTDGI-Lumen-AO-Comparison.md';target.write_text('\n'.join(lines),encoding='utf-8')
    (capture/'md-checked.json').write_text(json.dumps({'alignment':alignment,'withinBudget':True,'markdown':str(target)},indent=2),encoding='utf-8')
    print(target)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('capture',type=Path)
    build(parser.parse_args().capture)
