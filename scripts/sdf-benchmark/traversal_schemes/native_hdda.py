"""原 HDDA: independent traversal scheme definition."""
from .common import Scheme


def prepare(context):
    return context.binary_storage()


SCHEME = Scheme('hdda', '原 HDDA', 'trace_hdda.wgsl', 'Aligned 2/4/8/16/32/64-cell OR hierarchy.', 'NanoVDB HDDA concepts adapted to a dense grid; not the original VDB implementation', prepare)
