"""Interactive Kajiya irradiance cache with Kajiya RTDGI and its internal filters."""
from pathlib import Path
import runpy
from falcor import *


factory = runpy.run_path(str(Path(__file__).with_name('KajiyaRTDGI.py')))['render_graph_KajiyaRTDGI']
KajiyaCacheRTDGI = factory(backend='kajiya', pass_name='WorldCache')
KajiyaCacheRTDGI.name = 'KajiyaCacheRTDGI'
KajiyaCacheRTDGI.unmarkOutput('WorldCache.color')
KajiyaCacheRTDGI.addPass(createPass('ToneMapper', {'autoExposure': False}), 'Display')
KajiyaCacheRTDGI.addEdge('WorldCache.color', 'Display.src')
KajiyaCacheRTDGI.markOutput('Display.dst')
try:
    m.addGraph(KajiyaCacheRTDGI)
except NameError:
    pass
