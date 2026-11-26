"""Run existing QA verbatim except redirect artifacts; optional Snap isolation case."""
import os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
case=os.environ.get('SNAP_REGRESSION','native')
file={'native':'native_integration.py','qa':'qa.py','isolation':'isolation.py','snap-isolation':'isolation.py'}[case]
source=(ROOT/'scripts/falcor-traversal'/file).read_text()
for old in ('build/falcor-traversal/native-integration-results','build/falcor-traversal/native-integration-isolation','build/falcor-traversal/isolation','build/falcor-traversal/qa'):
    source=source.replace(old,'build/falcor-traversal/brick-roma-snap16-1126/regression/'+case)
if case=='snap-isolation':
    source=source.replace("(('amd-brixelizer-native',) if native else ('sdf','sdf-enhanced','dda','hdda','hdda-packed','fast-hdda','roma-snap','roma-nosnap','hwrt','brixelizer'))","('aabb-roma-brick-snap16',)")
exec(compile(source,str(ROOT/'scripts/falcor-traversal'/file),'exec'))
