"""Experimental original-style RTDGI screen pipeline over independent native caches.

Native-style horizon AO and its filters run internally; no external AO pass is
required. A visibility texture (open=1) can optionally override this guide through
WorldCache.rtdgiOcclusion. See docs for adaptation/fidelity limits.
"""
from falcor import *
from pathlib import Path
import runpy


def render_graph_KajiyaRTDGI(backend='wc', pass_name='WorldCache'):
    if backend not in ('wc', 'sharc', 'kajiya', 'ddgi'):
        raise ValueError('backend must be wc, sharc, kajiya, or ddgi')
    # Keep the same reconstruction/accumulation chain as the ordinary entries.
    # RTDGI bypasses both at runtime; switching modes must not require a new graph.
    factory = runpy.run_path(str(Path(__file__).with_name('DDGIAccumulated.py')))['render_graph_DDGIAccumulated']
    graph = factory('half', interactive=True, world_cache=backend != 'ddgi', pass_name=pass_name)
    graph.name = 'KajiyaRTDGI_' + backend
    graph.unmarkOutput('Display.dst')
    graph.getPass(pass_name).set_properties({
        'worldCache': backend != 'ddgi', 'sharc': backend == 'sharc',
        'kajiya': backend == 'kajiya', 'kajiyaRTDGI': True,
        'commonCacheGather': True, 'gatherDiffuse': True, 'gatherSpecular': False,
        'finalGather': True, 'halfResolutionGather': True, 'restirGather': False,
        'useRTXDI': False, 'useWRC': False, 'wrcScreenCache': False,
    })
    graph.markOutput('Accumulate.output')
    graph.markOutput(pass_name + '.color')  # Retain raw-output compatibility for existing experiments.
    return graph


KajiyaRTDGI = render_graph_KajiyaRTDGI()
try:
    m.addGraph(KajiyaRTDGI)
except NameError:
    pass
