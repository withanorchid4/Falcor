"""块打包 HDDA: independent traversal scheme definition."""
from .common import Scheme


def prepare(context):
    return context.packed_storage(context.packed_full_levels)


SCHEME = Scheme('hdda-packed', '块打包 HDDA', 'trace_hdda_packed.wgsl', '4-cubed masks and cached leaf DDA; compact or full skip topology.', 'Godot HDDAGI storage/cache ideas; float stepping', prepare)
