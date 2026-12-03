"""Convert all 128 saved EXRs to fixed-exposure PNG and a local gallery. No GPU."""
from pathlib import Path
import sys,json
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR
from PIL import Image
D=R/'build/wc-dense-convergence-20261203/run64'
O=D/'all-frames';O.mkdir(exist_ok=False)
def read(path):
 with OpenEXR.File(str(path)) as f:
  c=f.channels()
  if 'RGBA' in c:return c['RGBA'].pixels.copy()
  raise ValueError('RGBA required: '+str(path))
ref=read(D/'final-256.exr');mask=ref[:,:,3]>.5
white=max(float(np.percentile(ref[:,:,:3][mask],99)),np.finfo(float).tiny)
def save(tag):
 a=read(D/(tag+'.exr'));rgb=np.clip(np.maximum(a[:,:,:3],0)/white,0,1)**(1/2.2);rgb[~mask]=0
 Image.fromarray(np.uint8(np.rint(rgb*255))).save(O/(tag+'.png'))
for i in range(1,129):save(f'frame-{i:03d}-64')
save('final-256');save('old-64')
m=json.loads((D/'metrics.json').read_text(encoding='utf-8'))
data=json.dumps(m['curve'])
page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WC 逐帧缓存图像</title><style>
/* Large paired inspection view above a complete frame index. */
:root{--bg:#f5f7fa;--fg:#202e3e;--muted:#526477;--line:#cad3df;--surface:#fff;--accent:#226780;--body:Segoe UI,Microsoft YaHei,sans-serif;--heading:Bahnschrift,Microsoft YaHei,sans-serif}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#17212d;--fg:#e2eaf2;--muted:#acbacb;--line:#435365;--surface:#202e3e;--accent:#91cddd;color-scheme:dark}}:root[data-theme="dark"]{--bg:#17212d;--fg:#e2eaf2;--muted:#acbacb;--line:#435365;--surface:#202e3e;--accent:#91cddd;color-scheme:dark}
body{background:var(--bg);color:var(--fg);font:16px/1.6 var(--body);margin:0;padding:24px max(16px,env(safe-area-inset-left,0px))}main{max-width:1300px;margin:auto}h1,h2{font-family:var(--heading)}.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}figure{margin:0;min-width:0}img{width:100%;display:block;image-rendering:auto}figcaption{color:var(--muted)}.controls{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-block:20px}input[type=range]{flex:1;min-width:150px}button{cursor:pointer;background:var(--surface);color:var(--fg);border:1px solid var(--line);padding:7px 14px}a{color:var(--accent)}.thumbs{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.thumbs button{padding:4px}#stats{font-variant-numeric:tabular-nums}:focus-visible{outline:2px solid var(--accent)}@media(max-width:650px){.pair{grid-template-columns:1fr}}
</style><body><main><h1>WC 逐帧缓存图像</h1><p>方向光从 200 降至 25。每个正常训练帧之后，用 320×180、每像素固定 64 条半球射线只读评估缓存。以下 128 张图采用相同曝光与显示变换，未加入主表面直接光及缓存未命中回退光照。</p><div class="controls"><button id="prev">上一帧</button><button id="play">播放</button><button id="next">下一帧</button><label for="frame">帧</label><input id="frame" type="range" min="1" max="128" value="1"><output id="label">1 / 128</output></div><p id="stats"></p><div class="pair"><figure><a id="full" href="frame-001-64.png"><img id="current" src="frame-001-64.png" alt="当前训练帧"></a><figcaption id="caption"></figcaption></figure><figure><a href="final-256.png"><img src="final-256.png" alt="新稳定参考"></a><figcaption>新稳定参考：灯光变化后 128＋4096 帧，256 方向查询</figcaption></figure></div><p>第 63 帧为候选 T90；方向积分精度检查未通过。图像为缓存漫反射贡献，点击可打开 PNG。原始 EXR 保留在上一级实验目录。</p><h2>全部 128 帧</h2><div class="thumbs">THUMBNAILS</div><p><a href="../metrics.json">逐帧 RMSE 数据</a> · <a href="../report.html">实验报告</a></p></main><script>
const data=CURVEDATA;let timer=null;const slider=document.getElementById('frame');
function show(n){n=Math.max(1,Math.min(128,n));slider.value=n;const tag='frame-'+String(n).padStart(3,'0')+'-64.png';document.getElementById('current').src=tag;document.getElementById('full').href=tag;document.getElementById('label').textContent=n+' / 128';document.getElementById('caption').textContent='灯光变化后第 '+n+' 帧';const r=data[n-1];document.getElementById('stats').textContent='RMSE：'+r.rmse_vs_final256.toFixed(6)+'　剩余误差：'+(r.normalized_rmse*100).toFixed(2)+'%';}
slider.oninput=()=>show(+slider.value);document.getElementById('prev').onclick=()=>show(+slider.value-1);document.getElementById('next').onclick=()=>show(+slider.value+1);document.getElementById('play').onclick=function(){if(timer){clearInterval(timer);timer=null;this.textContent='播放';}else{timer=setInterval(()=>show(+slider.value%128+1),180);this.textContent='暂停';}};document.querySelectorAll('[data-frame]').forEach(b=>b.onclick=()=>{show(+b.dataset.frame);document.getElementById('frame').scrollIntoView({block:'center'});});document.addEventListener('keydown',e=>{if(e.key==='ArrowLeft'){e.preventDefault();show(+slider.value-1);}if(e.key==='ArrowRight'){e.preventDefault();show(+slider.value+1);}});show(1);
</script></body></html>'''
thumbs=''.join(f'<button data-frame="{i}" aria-label="查看第{i}帧"><img loading="lazy" src="frame-{i:03d}-64.png" alt="第{i}帧">第 {i} 帧</button>' for i in range(1,129))
(O/'index.html').write_text(page.replace('THUMBNAILS',thumbs).replace('CURVEDATA',data),encoding='utf-8')
print(O/'index.html')
