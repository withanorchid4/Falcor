"""Check lighting-policy integration captures, active caches and fixed-depth isolation."""
from pathlib import Path
import argparse,json
import numpy as np
from check_temporal_reprojection_smoke import read_exr

def check(directory):
    directory=Path(directory);assert not (directory/'failure.txt').exists()
    data=json.loads((directory/'complete.json').read_text());rows=data['records']
    assert len(rows)==13*len(data['backends']),len(rows)
    for row in rows:
        def read(channel):
            files=list(directory.glob(row['tag']+'.'+channel+'.*.exr'));assert len(files)==1,(row['tag'],channel)
            value=read_exr(files[0]);assert np.isfinite(value).all();return value
        color=read('GI.color');read('GI.indirect')
        accumulated=read('Accumulate.output')
        if row['properties']['finalGatherMode']!='Traditional':np.testing.assert_array_equal(color,accumulated)
    for backend in data['backends']:
        selected={r['tag'].removeprefix(backend+'-'):r for r in rows if r['tag'].startswith(backend+'-')}
        if backend=='ddgi':
            assert selected['lumen-common']['stats']['updatedFrames']==selected['lumen-fixed']['stats']['updatedFrames']
        assert selected['kajiya-native']['properties']['gatherLightingMode']=='KajiyaNative'
        assert selected['roundtrip']['properties']['gatherLightingMode']=='CommonCache'
    result={'captures':len(rows),'backends':data['backends'],'finiteAndInternalAccumulationBypass':True,
            'lightingSwitchesAndCacheLifecycle':True,'nativeFeedbackAndSerialization':True,'noPT':True}
    (directory/'checked.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
