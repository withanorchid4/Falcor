"""Native AMD GI steady workload for Nsight; render frames through normal Present loop.
Launch at 1920x1080; capture after frame 8192. No PT or screenshot IO during capture.
"""
from falcor import *
from pathlib import Path
import runpy
import sys
R = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(R / 'scripts'))
factory = runpy.run_path(str(R / 'scripts/AmdGI12.py'))['render_graph_AmdGI12']
g = factory(bucket_bits=14, tile_bits=4, common_fg=False)
g.updatePass('Visibility', {'adjustShadingNormals': True})
p = g.getPass('WorldCache')
p.set_properties({'amdGI12Diagnostics': False, 'primaryShadingNormalCorrection': True})
m.addGraph(g)
m.setActiveGraph(g)
m.loadScene(str(R / 'scripts/scenes/SponzaLambert.pyscene'))
m.clock.pause()
m.scene.animated = False
m.scene.getLight('Atrium Point').active = False
m.scene.getLight('Atrium Sun').active = True
m.scene.getLight('Atrium Sun').intensity = float3(50.)
# Keep native PIX GPU markers, without the internal timestamp-query profiler.
m.profiler.enabled = False
