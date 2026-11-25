"""Optional standalone graph. Loading this script does not modify any existing graph."""
from falcor import RenderGraph, createPass


def render_graph_RayTraversalExperiment():
    graph = RenderGraph("RayTraversalExperiment")
    graph.addPass(createPass("RayTraversalExperiment", {"enabled": False}), "Experiment")
    graph.markOutput("Experiment.color")
    graph.markOutput("Experiment.result")
    return graph


RayTraversalExperiment = render_graph_RayTraversalExperiment()
try:
    m.addGraph(RayTraversalExperiment)
except NameError:
    pass
