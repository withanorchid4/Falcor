"""Require uncapped FP32 static averaging, then bounded motion and convergence on stop."""
from pathlib import Path
import argparse, json
import numpy as np
from check_temporal_reprojection_smoke import read_exr


def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text())
    assert len([r for r in records if not r['tag'].startswith('converged-')])==366
    configuration=directory/'configuration.json'
    raw_channel=json.loads(configuration.read_text())['rawChannel'] if configuration.exists() else 'DDGI.color'
    def read(tag,channel):
        paths=list(directory.glob(tag+'.'+channel+'.*.exr'))
        assert len(paths)==1,(tag,channel)
        return read_exr(paths[0])
    def color(tag,channel):return read(tag,channel)[...,:3].astype(np.float64)
    total=None
    early,late,raw_late=[],[],[]
    max_error=0.
    for i in range(1,257):
        tag='static-%03d'%i
        raw=color(tag,raw_channel);result=color(tag,'Accumulate.output')
        total=raw if total is None else total+raw
        error=float(np.max(abs(result-total/i)))
        max_error=max(max_error,error)
        assert error<3e-6,(tag,'not a full-precision arithmetic mean',error)
        history=read(tag,'Accumulate.historyLength')[...,0]
        np.testing.assert_array_equal(history,np.full_like(history,i))
        if 33<=i<=64:early.append(result[30:90,40:120])
        if i>=225:late.append(result[30:90,40:120]);raw_late.append(raw[30:90,40:120])
    for i in range(1,13):
        h=read('moving-%03d'%i,'Accumulate.historyLength')[...,0]
        assert np.median(h)>1 and h.max()<=16,('moving history retained static sample count',i,h.max())
    # The optional count diagnostic is FP16. Bilinearly seeded counts at screen
    # edges can be fractional/rounded; use the fully covered central ROI for the
    # exact stopped-mean comparison. Cold static averaging above checks every pixel.
    roi=(slice(30,90),slice(40,120))
    first=color('stop-001','Accumulate.output')[roi]
    first_count=read('stop-001','Accumulate.historyLength')[...,0][roi].astype(np.float64)
    stopped_sum=first*first_count[...,None]
    for i in range(2,97):
        tag='stop-%03d'%i
        stopped_sum+=color(tag,raw_channel)[roi]
        h=read(tag,'Accumulate.historyLength')[...,0][roi]
        np.testing.assert_array_equal(h,first_count+i-1)
        error=float(np.max(abs(color(tag,'Accumulate.output')[roi]-stopped_sum/h[...,None])))
        assert error<3e-6,(tag,'stopped history did not resume progressive averaging',error)
    assert np.median(h)>100,('history capped after stopping',np.median(h))
    for tag in ('reset','resize'):
        np.testing.assert_array_equal(color(tag,'Accumulate.output'),color(tag,raw_channel))
        h=read(tag,'Accumulate.historyLength')[...,0]
        np.testing.assert_array_equal(h,np.ones_like(h))
    luma=np.array([.2126,.7152,.0722])
    rms=lambda frames:float(np.sqrt(np.mean(np.var(np.stack(frames)@luma,axis=0,ddof=1))))
    early_rms,late_rms,raw_rms=map(rms,(early,late,raw_late))
    assert late_rms<early_rms*.75,('stationary fluctuation did not keep decreasing',early_rms,late_rms)
    report={'frames':366,'staticFrames':256,'maxArithmeticMeanError':max_error,
            'earlyStaticTemporalRMS':early_rms,'lateStaticTemporalRMS':late_rms,'lateRawTemporalRMS':raw_rms,
            'stoppedHistoryCount':float(np.median(first_count)+95),
            'note':'Arithmetic mean of the actual raw frames, not a PT reference; no static FP16 feedback or clamp.'}
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
