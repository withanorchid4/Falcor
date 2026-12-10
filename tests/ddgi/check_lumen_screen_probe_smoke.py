"""Check mode/contract transitions and direct-shadow history invalidation."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text())
    tags={r['tag'] for r in records}
    assert len(records)==46,len(records)
    assert {'native-lighting','comparison-lighting','traditional','simplified','return',
            'shadow-before','shadow-moved','shadow-settled'}<=tags
    def image(tag,channel):
        paths=list(directory.glob(tag+'.'+channel+'.*.exr'));assert len(paths)==1,(tag,channel)
        return read_exr(paths[0]).astype(np.float64)
    for record in records:
        tag=record['tag'];p=record['properties'];s=record['stats']
        raw=image(tag,'GI.color')
        if p['finalGatherMode'] in ('LumenScreenProbeGather','KajiyaRTDGI') and p['enableGI']:
            key='lumenScreenProbeStageMask' if s['lumenScreenProbeGather'] else 'kajiyaRTDGIStageMask'
            assert s[key]==131071,(tag,s[key])
            np.testing.assert_array_equal(raw,image(tag,'Accumulate.output'))
        if tag=='native-lighting': assert not s['comparisonLighting']
        if tag=='comparison-lighting': assert s['comparisonLighting']
    direct=lambda tag:image(tag,'GI.color')[...,:3]-image(tag,'GI.indirect')[...,:3]
    moved=direct('shadow-moved');current=image('shadow-moved','GI.unfilteredColor')[...,:3]
    error=float(np.max(abs(moved-current)))
    assert error<2e-6,('moved occluder retained stale direct history',error)
    change=float(np.mean(abs(current-image('shadow-before','GI.unfilteredColor')[...,:3])))
    assert change>.001,('shadow test did not exercise a lighting change',change)
    report={'captures':len(records),'modeAndContractTransitionsPassed':True,
            'movedShadowDirectHistoryError':error,'shadowRawMeanChange':change,'noPT':True}
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
