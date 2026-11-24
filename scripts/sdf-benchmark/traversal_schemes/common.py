"""Shared resources and pipeline plumbing; no traversal algorithm lives here."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import wgpu
from shader_utils import specialize_shader
from .storage import build_hierarchy, build_packed_hierarchy

SHADER_DIR = Path(__file__).resolve().parents[1]


@dataclass
class Storage:
    key: str
    buffers: dict
    constants: dict
    report: dict
    trace_bytes: int
    build_gpu_ms: float


@dataclass(frozen=True)
class Scheme:
    name: str
    label: str
    shader: str
    description: str
    provenance: str
    prepare: Callable

    def describe(self):
        return dict(name=self.name, label=self.label, shader=self.shader,
                    description=self.description, provenance=self.provenance)


class BuildContext:
    """One voxelization; lazily create only storage requested by selected schemes."""
    def __init__(self, device, occupancy, dims, repeats=10, packed_full_levels=False):
        self.device = device
        self.occupancy = occupancy
        self.dims = dims
        self.repeats = repeats
        self.packed_full_levels = packed_full_levels
        self.cache = {}

    def occupancy_storage(self):
        if 'occupancy' not in self.cache:
            self.cache['occupancy'] = Storage('occupancy', {0: self.occupancy['buffer']}, {},
                dict(method='Shared voxel occupancy; no additional structure'), self.occupancy['bytes'], 0.)
        return self.cache['occupancy']

    def binary_storage(self):
        if 'binary' not in self.cache:
            buffer, constants, report = build_hierarchy(self.device, self.occupancy, self.dims, repeats=self.repeats)
            self.cache['binary'] = Storage('binary', {0: self.occupancy['buffer'], 3: buffer}, constants,
                report, self.occupancy['bytes'] + report['bytes'], report['gpu_ms_median'])
        return self.cache['binary']

    def packed_storage(self, full_levels=False):
        key = 'packed-full' if full_levels else 'packed-compact'
        if key not in self.cache:
            buffer, constants, report = build_packed_hierarchy(self.device, self.occupancy, self.dims,
                repeats=self.repeats, full_levels=full_levels)
            self.cache[key] = Storage(key, {3: buffer}, constants, report, report['bytes'], report['gpu_ms_median'])
        return self.cache[key]

    def describe_builds(self):
        return {key: dict(build_gpu_ms=value.build_gpu_ms, report=value.report)
                for key, value in self.cache.items()}


def compile_scheme(context, scheme, constants, *, entry_point='main', inputs=None, result_count=None):
    storage = scheme.prepare(context)
    parameters = dict(constants, **storage.constants, BITSET=str(context.occupancy['bitset']).lower())
    code = specialize_shader((SHADER_DIR / scheme.shader).read_text(), parameters)
    pipeline = context.device.create_compute_pipeline(layout='auto', compute={
        'module': context.device.create_shader_module(code=code), 'entry_point': entry_point})
    count = int(constants['WIDTH']) * int(constants['HEIGHT']) if result_count is None else int(result_count)
    result = context.device.create_buffer(size=count * 16, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC)
    resources = dict(storage.buffers)
    resources[1] = result
    if entry_point == 'test_main':
        if inputs is None:
            raise ValueError('Explicit-ray entry requires an input ray buffer')
        resources[2] = inputs
    group = context.device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=[
        {'binding': binding, 'resource': {'buffer': buffer}} for binding, buffer in sorted(resources.items())])
    return dict(name=scheme.name, omega=None, screen=False, pipeline=pipeline, result=result,
                group=group, times=[], scheme=scheme, storage=storage)
