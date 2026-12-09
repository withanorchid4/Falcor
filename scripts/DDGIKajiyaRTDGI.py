"""Interactive DDGI backend with Kajiya RTDGI gather and its internal filters."""
from pathlib import Path
import runpy
from falcor import *


factory = runpy.run_path(str(Path(__file__).with_name('KajiyaRTDGI.py')))['render_graph_KajiyaRTDGI']
DDGIKajiyaRTDGI = factory(backend='ddgi', pass_name='DDGI')
DDGIKajiyaRTDGI.name = 'DDGIKajiyaRTDGI'
DDGIKajiyaRTDGI.unmarkOutput('Accumulate.output')
DDGIKajiyaRTDGI.unmarkOutput('DDGI.color')
DDGIKajiyaRTDGI.markOutput('Display.dst')
try:
    m.addGraph(DDGIKajiyaRTDGI)
except NameError:
    pass
