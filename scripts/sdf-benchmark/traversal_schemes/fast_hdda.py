"""FastHDDA: independent traversal scheme definition."""
from .common import Scheme


def prepare(context):
    return context.packed_storage(False)


SCHEME = Scheme('fast-hdda', 'FastHDDA', 'trace_fast_hdda.wgsl', 'Unified stepping with per-level exit times on compact packed occupancy.', 'Once Human GDC 2025 slides 123/128 flow adaptation; robust float boundaries', prepare)
