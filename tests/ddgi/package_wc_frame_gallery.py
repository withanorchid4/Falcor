"""Package the existing gallery into one offline HTML; PNGs embedded once."""
from pathlib import Path
import base64,json,re
R=Path(__file__).resolve().parents[2]
D=R/'build/wc-dense-convergence-20261203/run64/all-frames'
s=(D/'index.html').read_text(encoding='utf-8')
assets={p.name:'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode('ascii') for p in sorted(D.glob('frame-*-64.png'))}
assets['final-256.png']='data:image/png;base64,'+base64.b64encode((D/'final-256.png').read_bytes()).decode('ascii')
assert len(assets)==129
# Move static image references into a single shared JS asset map, avoiding duplicate data URIs.
s=re.sub(r'src="([^"]+\.png)"',lambda m:'data-image="'+m[1]+'"' if m[1] in assets else m[0],s)
s=re.sub(r'href="([^"]+\.png)"',lambda m:'data-link="'+m[1]+'"' if m[1] in assets else m[0],s)
s=s.replace("document.getElementById('current').src=tag;document.getElementById('full').href=tag;","document.getElementById('current').src=assets[tag];document.getElementById('full').href=assets[tag];")
s=s.replace('<script>','<script>\nconst assets='+json.dumps(assets,separators=(',',':'))+';\ndocument.querySelectorAll("[data-image]").forEach(e=>e.src=assets[e.dataset.image]);document.querySelectorAll("[data-link]").forEach(e=>e.href=assets[e.dataset.link]);\n',1)
s=s.replace('图像为缓存漫反射贡献，点击可打开 PNG。原始 EXR 保留在上一级实验目录。','图像为缓存漫反射贡献。全部图片与逐帧误差数据已内嵌，本文件可离线浏览。')
s=s.replace('<p><a href="../metrics.json">逐帧 RMSE 数据</a> · <a href="../report.html">实验报告</a></p>','')
s=s.replace('<title>WC 逐帧缓存图像</title>','<title>WC 逐帧缓存图像</title>')
target=D.parent/'wc-128-frames-standalone.html'
assert not target.exists(),'Refusing overwrite'
target.write_text(s,encoding='utf-8')
assert not re.search(r'(?:src|href)="(?!data:|#)[^"]+"',s)
assert len(re.findall(r'data-frame="\d+"',s))==128
print(target)
print(f'{target.stat().st_size/1048576:.2f} MiB; 129 embedded PNGs; no external file references')
