"""Run ONLY small GPU semantic QA in isolated cwd, then check CPU expectations.
Caller coordinates GPU availability and supplies an independently prepared runtime.
No runtime files are copied or linked. No performance conclusion is generated.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import numpy as np
ROOT=Path(__file__).resolve().parents[2]


def check_inputs(fixtures, gpu=False):
    if not isinstance(fixtures,list) or not fixtures:
        raise ValueError('At least one fixture is required')
    folders=[Path(f).resolve() for f in fixtures]
    if len(set(folders))!=len(folders):
        raise ValueError('Duplicate fixture directory')
    for folder in folders:
        header=folder/'header.bin'
        if header.stat().st_size!=16:
            raise ValueError(f'Invalid header size: {folder}')
        nx,ny,nz,count=map(int,np.fromfile(header,dtype='<u4'))
        if not all(0<d<=1024 for d in (nx,ny,nz)) or not 0<count<=8192:
            raise ValueError(f'Invalid dimensions/ray count: {folder}')
        words=sum(2*((nx+e-1)//e)*((ny+e-1)//e)*((nz+e-1)//e) for e in (4,16,64,256))
        sizes={'occupied.bin':4*((nx*ny*nz+31)//32),'rays.bin':32*count,
               'cpu-result.bin':16*count,'cpu-masks.bin':4*words}
        if gpu: sizes.update({'gpu-result.bin':16*count,'gpu-masks.bin':4*words})
        for name,size in sizes.items():
            if size<=0 or (folder/name).stat().st_size!=size:
                raise ValueError(f'Invalid {name} size: {folder}, expected {size}')
        expected=np.fromfile(folder/'cpu-result.bin',dtype='<f4')
        if not np.isfinite(expected).all():
            raise ValueError(f'Nonfinite CPU expected result: {folder}')
    return folders


def validate(fixtures):
    records=[]
    for folder in check_inputs(fixtures,gpu=True):
        a=np.fromfile(folder/'cpu-result.bin',dtype='<f4').reshape(-1,4)
        b=np.fromfile(folder/'gpu-result.bin',dtype='<f4').reshape(-1,4)
        assert a.shape==b.shape,(folder,a.shape,b.shape)
        am=np.fromfile(folder/'cpu-masks.bin',dtype='<u4')
        bm=np.fromfile(folder/'gpu-masks.bin',dtype='<u4')
        mask_diff=int(np.count_nonzero(am!=bm)) if am.shape==bm.shape else -1
        state=int(np.count_nonzero(a[:,2:]!=b[:,2:]))
        visits=int(np.count_nonzero(a[:,1]!=b[:,1]))
        depth=np.abs(a[:,0]-b[:,0])
        # Allow FP32 arithmetic contraction, never waive state/count/mask differences.
        tolerance=2e-5+2e-6*np.abs(a[:,0])
        depth_bad=int(np.count_nonzero(depth>tolerance))
        record=dict(directory=str(folder),maskWordMismatches=mask_diff,stateMismatches=state,
                    visitMismatches=visits,depthMismatches=depth_bad,maxDepthError=float(np.max(depth)))
        records.append(record)
        assert np.isfinite(b).all() and mask_diff==state==visits==depth_bad==0,record
    return records


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--executable',type=Path)
    ap.add_argument('--cpu-report',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--timeout',type=int,default=180)
    ap.add_argument('--validate-only',action='store_true')
    args=ap.parse_args()
    cfg=json.loads(args.cpu_report.read_text(encoding='utf-8'))
    assert cfg['passed'] and cfg['differentialHitDepthStatusMismatches']==0
    check_inputs(cfg['fixtures'],gpu=args.validate_only)
    args.output.mkdir(parents=True,exist_ok=False)
    if not args.validate_only:
        assert args.executable and args.executable.is_file()
        # Refuse to overwrite previously captured GPU evidence.
        for f in cfg['fixtures']:
            assert not (Path(f)/'gpu-result.bin').exists() and not (Path(f)/'gpu-masks.bin').exists()
        completion=args.output.resolve()/'completed.json'
        config=args.output.resolve()/'config.json'
        config.write_text(json.dumps(dict(fixtures=cfg['fixtures'],completion=str(completion))),encoding='utf-8')
        cwd=args.output.resolve()/'cwd';cwd.mkdir()
        cmd=[str(args.executable.resolve()),'--headless','--enable-debug-layer','--script',
             str(ROOT/'scripts/falcor-traversal/vvgi_sync_gpu_qa.py'),'--logfile',str(args.output.resolve()/'falcor.log')]
        with (args.output/'console.log').open('w',encoding='utf-8') as log:
            subprocess.run(cmd,cwd=cwd,env=dict(os.environ,VVGI_SYNC_CONFIG=str(config)),
                stdout=log,stderr=subprocess.STDOUT,check=True,timeout=args.timeout)
        assert completion.is_file() and json.loads(completion.read_text())['completed']
    records=validate(cfg['fixtures'])
    (args.output/'validation.json').write_text(json.dumps(dict(passed=True,cases=records),indent=2),encoding='utf-8')
    print('VVGI_SYNC_GPU_QA_PASS')


if __name__=='__main__':main()
