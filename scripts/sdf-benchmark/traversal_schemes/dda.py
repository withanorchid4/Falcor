"""普通 DDA: independent traversal scheme definition."""
from .common import Scheme


def prepare(context):
    return context.occupancy_storage()


SCHEME = Scheme('dda', '普通 DDA', 'trace_dda.wgsl', 'Incremental voxel DDA on source occupancy; no hierarchy.', 'Amanatides & Woo; Falcor SDFSBS tied-axis stepping', prepare)
