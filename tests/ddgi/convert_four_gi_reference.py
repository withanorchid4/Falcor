"""Convert synchronized Mogwai NPY reference readbacks to EXR on host Python."""
from pathlib import Path
import argparse,sys,json
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args()
meta=json.loads((a.directory/'complete.json').read_text(encoding='utf-8'))
assert meta.get('status')=='complete',meta.get('status')
files=[]
for path in a.directory.glob('*.npy'):
    data=np.load(path,allow_pickle=False)
    if data.ndim==2:data=data[:,:,None]
    assert data.ndim==3 and data.shape[-1]<=4 and np.isfinite(data).all(),(path,data.shape)
    out=path.with_suffix('.exr')
    if out.exists():raise FileExistsError(out)
    channels={name:np.ascontiguousarray(data[:,:,i],dtype=np.float32) for i,name in enumerate(('R','G','B','A')[:data.shape[-1]])}
    OpenEXR.File({},channels).write(str(out));files.append(out.name)
(a.directory/'conversion.json').write_text(json.dumps({'source':'raw synchronized NPY float readbacks','new_pt_seconds':0,'files':files},indent=2),encoding='utf-8')
print('Converted',len(files),'reference buffers')
