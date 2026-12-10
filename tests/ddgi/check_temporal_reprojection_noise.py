"""Report fluctuation reduction and measured compute time; no PT accuracy claim."""
from pathlib import Path
import argparse, json
import numpy as np
from check_temporal_reprojection_smoke import read_exr


def check(directory):
    directory=Path(directory)
    assert (directory/'complete.txt').is_file() and not (directory/'failure.txt').exists()
    def read(i,channel):
        paths=list(directory.glob('pan-%02d.%s.*.exr'%(i,channel)))
        assert len(paths)==1,(i,channel)
        image=read_exr(paths[0])
        assert image.shape[:2]==(120,160)
        return image[30:90,40:120]
    configuration=directory/'configuration.json'
    channel=json.loads(configuration.read_text())['rawChannel'] if configuration.exists() else 'DDGI.color'
    raw=np.stack([read(i,channel)[...,:3] for i in range(32)])
    filtered=np.stack([read(i,'Accumulate.output')[...,:3] for i in range(32)])
    history=np.stack([read(i,'Accumulate.historyLength')[...,0] for i in range(32)])
    luma=np.array([.2126,.7152,.0722])
    raw_rms=float(np.sqrt(np.mean(np.var(raw@luma,axis=0,ddof=1))))
    filtered_rms=float(np.sqrt(np.mean(np.var(filtered@luma,axis=0,ddof=1))))
    assert raw_rms>1e-4,'fixture must actually contain noise'
    assert filtered_rms<raw_rms*.8,'filter did not reduce temporal fluctuation'
    assert np.median(history)>=4 and history.max()<=16
    assert abs(float(raw.mean()-filtered.mean()))<.01,'large brightness shift'
    timing=json.loads((directory/'timing.json').read_text())
    gpu=[v['records'] for k,v in timing['events'].items() if k.endswith('/TemporalReprojection/gpu_time')]
    assert len(gpu)==1 and len(gpu[0])>=16
    report={'frames':32,'ROI':[40,30,120,90], 'rawTemporalRMS':raw_rms,'filteredTemporalRMS':filtered_rms,
            'filteredOverRaw':filtered_rms/raw_rms,'rawMean':float(raw.mean()),'filteredMean':float(filtered.mean()),
            'gpuResolution':[1280,720],'gpuMedianMs':float(np.median(gpu[0])),'gpuSamples':len(gpu[0]),
            'note':'Temporal fluctuation on a slow-moving diffuse plane, not PT error; timing reflects local GPU load.'}
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
