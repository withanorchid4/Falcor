"""Native Kajiya irradiance cache with shared diffuse half-resolution FG."""
from pathlib import Path
import runpy
factory = runpy.run_path(str(Path(__file__).with_name('DDGIAccumulated.py')))['render_graph_DDGIAccumulated']
Kajiya = factory('half', interactive=True, world_cache=True)
Kajiya.name = 'Kajiya'
Kajiya.getPass('WorldCache').set_properties({
    'kajiya': True, 'sharc': False, 'commonCacheGather': True,
    'gatherDiffuse': True, 'gatherSpecular': False,
    'restirGather': False, 'useRTXDI': False,
    'useWRC': False, 'wrcScreenCache': False,
})
try: m.addGraph(Kajiya)
except NameError: pass
