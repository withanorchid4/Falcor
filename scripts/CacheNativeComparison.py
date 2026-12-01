"""Primary comparison: native cache updates, common half-resolution FG consumer.
Common-bank CacheExperiment remains a separate controlled-path ablation.
"""
from DDGIAccumulated import render_graph_DDGIAccumulated


def render_graph_CacheNativeComparison(backend='wc', compact=True):
    """Select native 'wc', 'sharc', or 'kajiya'; compact controls SHaRC keys only."""
    if backend not in ('wc', 'sharc', 'kajiya'):
        raise ValueError(backend)
    g = render_graph_DDGIAccumulated(mode='half', world_cache=True)
    g.getPass('WorldCache').set_properties({
        'worldCache': True,
        'kajiya': backend == 'kajiya',
        'sharc': backend == 'sharc',
        'sharcCompact': compact,
        'commonCacheGather': True,
        'sharcLocalOnlyGather': False,
        'worldCacheFilter': False,
        'finalGather': True,
        'halfResolutionGather': True,
        'gatherDiffuse': True,
        'gatherSpecular': False,
        'restirGather': False,
        'useRTXDI': False,
        'useWRC': False,
        'wrcScreenCache': False,
    })
    return g


CacheNativeComparison = render_graph_CacheNativeComparison()
try:
    m.addGraph(CacheNativeComparison)
except NameError:
    pass
