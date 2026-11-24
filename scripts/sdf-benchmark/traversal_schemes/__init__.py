"""Four peer traversal schemes; selecting one never selects another tracer."""
from .common import BuildContext, compile_scheme
from .dda import SCHEME as DDA
from .native_hdda import SCHEME as HDDA
from .packed_hdda import SCHEME as PACKED_HDDA
from .fast_hdda import SCHEME as FAST_HDDA

SCHEMES = {scheme.name: scheme for scheme in (DDA, HDDA, PACKED_HDDA, FAST_HDDA)}


def prepare_schemes(device, names, occupancy, dims, constants, *, repeats=10,
                    packed_full_levels=False, entry_point='main', inputs=None, result_count=None):
    if len(names) != len(set(names)):
        raise ValueError('Duplicate traversal schemes')
    unknown = set(names) - set(SCHEMES)
    if unknown:
        raise ValueError(f'Unknown traversal schemes: {sorted(unknown)}')
    context = BuildContext(device, occupancy, dims, repeats, packed_full_levels)
    modes = [compile_scheme(context, SCHEMES[name], constants, entry_point=entry_point,
              inputs=inputs, result_count=result_count) for name in names]
    return modes, context
