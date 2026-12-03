"""Experimental original-style RTDGI screen pipeline over independent native caches.

Native-style horizon AO and its filters run internally; no external AO pass is
required. A visibility texture (open=1) can optionally override this guide through
WorldCache.rtdgiOcclusion. See docs for adaptation/fidelity limits.
"""
from falcor import *


def render_graph_KajiyaRTDGI(backend='wc', pass_name='WorldCache'):
    if backend not in ('wc', 'sharc', 'kajiya', 'ddgi'):
        raise ValueError('backend must be wc, sharc, kajiya, or ddgi')
    graph = RenderGraph('KajiyaRTDGI_' + backend)
    graph.addPass(createPass('GBufferRT', {
        'samplePattern': 'Center', 'useAlphaTest': True, 'useDOF': False,
    }), 'Visibility')
    graph.addPass(createPass('RTXGIDDGI', {
        'worldCache': backend != 'ddgi', 'sharc': backend == 'sharc',
        'kajiya': backend == 'kajiya', 'kajiyaRTDGI': True,
        'commonCacheGather': True, 'gatherDiffuse': True, 'gatherSpecular': False,
        'finalGather': True, 'halfResolutionGather': False, 'restirGather': False,
        'useRTXDI': False, 'useWRC': False, 'wrcScreenCache': False,
    }), pass_name)
    for channel in ('vbuffer', 'viewW', 'mvec'):
        graph.addEdge('Visibility.' + channel, pass_name + '.' + channel)
    graph.markOutput(pass_name + '.color')
    return graph


KajiyaRTDGI = render_graph_KajiyaRTDGI()
try:
    m.addGraph(KajiyaRTDGI)
except NameError:
    pass
