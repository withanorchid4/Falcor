"""Primary-surface WorldCache view; select Display.dst for the normal rendering.

CacheSurfaceDisplay.dst bypasses FG reconstruction and progressive accumulation.
The cache keeps training normally. A missing key tries up to two coarser levels.
An existing black entry stays black; no local lighting is computed on a miss.
"""
from pathlib import Path
import runpy
from falcor import *

factory = runpy.run_path(str(Path(__file__).with_name('DDGIAccumulated.py')))['render_graph_DDGIAccumulated']
LumenWorldCacheSurface = factory('half', interactive=True, world_cache=True)
LumenWorldCacheSurface.name = 'LumenWorldCacheSurface'
# Native WorldCache scale: 0.128 m finest cells (then 0.256, 0.512, ...).
LumenWorldCacheSurface.getPass('WorldCache').set_properties({
    'commonScaleEnabled': False,
    'worldCacheFirstRadius': 5.12,
    'worldCacheResolution': 80,
})
LumenWorldCacheSurface.addPass(createPass('ToneMapper', {
    'autoExposure': False, 'useSceneMetadata': False, 'operator': 'Linear',
    'exposureCompensation': 0.0, 'filmSpeed': 100.0, 'fNumber': 1.0, 'shutter': 1.0,
}), 'CacheSurfaceDisplay')
LumenWorldCacheSurface.addEdge('WorldCache.surfaceCache', 'CacheSurfaceDisplay.src')
# First output is the diagnostic. The normal shaded view remains selectable.
LumenWorldCacheSurface.unmarkOutput('Display.dst')
LumenWorldCacheSurface.markOutput('CacheSurfaceDisplay.dst')
LumenWorldCacheSurface.markOutput('Display.dst')
try:
    m.addGraph(LumenWorldCacheSurface)
    m.setActiveGraph(LumenWorldCacheSurface)
except NameError:
    pass
