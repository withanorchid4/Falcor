"""UE 5.9 directional Screen Probe FG, hardware RT and fixed-depth hit lighting."""
from falcor import *
from pathlib import Path
import runpy

def render_graph_LumenScreenProbeGather(backend='ddgi', comparison_mode='LumenScreenProbeGather'):
    if backend not in ('ddgi', 'wc', 'sharc', 'kajiya'):
        raise ValueError(backend)
    if comparison_mode not in ('LumenScreenProbeGather', 'KajiyaRTDGI'):
        raise ValueError(comparison_mode)
    factory=runpy.run_path(str(Path(__file__).with_name('DDGIAccumulated.py')))['render_graph_DDGIAccumulated']
    graph=factory('half', interactive=True, world_cache=backend!='ddgi', pass_name='GI')
    graph.name=comparison_mode+'_'+backend
    graph.addEdge('Visibility.mvecW','GI.mvecW')
    graph.getPass('GI').set_properties({'worldCache':backend!='ddgi', 'sharc':backend=='sharc',
        'kajiya':backend=='kajiya', 'finalGatherMode':comparison_mode,
        'comparisonLighting':True, 'useRTXDI':False})
    graph.getPass('Accumulate').set_properties({'bypassDictionaryKey':'GI.internallyFiltered'})
    return graph

LumenScreenProbeGather=render_graph_LumenScreenProbeGather()
try: m.addGraph(LumenScreenProbeGather)
except NameError: pass
