"""Prepare the read-only report as HTML plus lossless full-resolution WebP assets."""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[2]
D=R/'build/four-gi-scenes-20261202/report'
html=(D/'report.html').read_text(encoding='utf-8')
# Artifact publisher supplies the outer skeleton; keep the same authored content.
html=html.split('<head>',1)[1].replace('</head><body>','').replace('</body></html>','')
html=html.replace('.png','.webp')
(D/'artifact.html').write_text(html,encoding='utf-8')
files={str(p.relative_to(D)).replace('\\','/'):str(p) for p in D.rglob('*.webp')}
(D/'publish-files.json').write_text(json.dumps(files,indent=2),encoding='utf-8')
print('files',len(files),'MiB',round(sum(Path(p).stat().st_size for p in files.values())/2**20,1))
