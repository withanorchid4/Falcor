"""CPU float32 reference for the GVDB HDDA port's documented semantics.

Based on NVIDIA/gvdb-voxels commit
8fa911ffbfd22c088cd5f003742b209bec83fb0c, cuda_gvdb_dda.cuh and
cuda_gvdb_raycast.cuh (Apache-2.0; LICENSE-GVDB.txt).
This is NOT an unmodified-upstream executable or an independent geometry oracle.
It retains the short stack and independent relative-time PrepareLeaf traversal.
The implicit binary OR topology, explicit zero axes, three-way tie fallback,
negative exact-boundary correction, coordinate-triggered ascent, safe stack
bounds and dynamic budget match the port's documented adaptations.
NumPy rounds individual operations to float32; GPU FMA/reassociation can differ.

API: reference(np.load(path)) -> Nx4 (world t, visits, hit, exhausted flag).
CLI: python gvdb_hdda_reference.py <fixture.npz> [--gpu <result.output>]
"""
from pathlib import Path
import argparse
import json
import numpy as np

F = np.float32
EPS = F(.001)
INF = F(np.finfo(np.float32).max)


class State:
    def __init__(self, pos, direction, times):
        self.pos = pos.copy()
        self.direction = direction.copy()
        self.step_sign = np.sign(direction).astype(np.int64)
        self.t = np.asarray(times, dtype=np.float32).copy()

    def prepare(self, vmin, size, leaf=False):
        position = self.pos + self.t[0] * self.direction
        relative = position - np.asarray(vmin, np.float32)
        q = relative if leaf else relative / F(size)
        floor = np.floor(q)
        self.p = floor.astype(np.int64)
        self.p[(self.direction < 0) & (q == floor)] -= 1
        self.delta = np.zeros(3, np.float32)
        self.side = np.full(3, INF, np.float32)
        for axis in range(3):
            if self.direction[axis] == 0:
                continue
            self.delta[axis] = abs(F(1 if leaf else size) / self.direction[axis])
            # Keep each scalar in float32; avoid Python scalar promotion.
            frac = F(F(self.p[axis]) - q[axis])
            factor = F(F(F(frac + F(.5)) * F(self.step_sign[axis])) + F(.5))
            side = F(factor * self.delta[axis])
            self.side[axis] = side if leaf else F(side + self.t[0])

    def next(self):
        x, y, z = self.side
        self.mask = np.array((x < y and x <= z, y < z and y <= x,
                              z < x and z <= y), dtype=np.int64)
        if not self.mask.any():
            self.mask[2] = 1
        axis = 0 if self.mask[0] else (1 if self.mask[1] else 2)
        self.t[1] = self.side[axis]

    def step(self):
        self.t[0] = self.t[1]
        self.side += self.mask.astype(np.float32) * self.delta
        self.p += self.mask * self.step_sign


def reference(fixture):
    dims = np.asarray(fixture['dims'], dtype=np.int64)
    lo = np.asarray(fixture['lo'], dtype=np.float32)
    cell = F(fixture['cell'])
    rays = np.asarray(fixture['rays'], dtype=np.float32)
    indices = np.flatnonzero(fixture['occ'])
    coords = np.stack((indices % dims[0], indices // dims[0] % dims[1],
                       indices // (dims[0] * dims[1])), axis=1)
    shape = dims.copy()
    levels = 0
    while True:
        shape = (shape + 1) // 2
        levels += 1
        if levels == 6 or not (shape > 1).any():
            break
    occupied = [{tuple(v) for v in coords >> level} for level in range(levels + 1)]
    budget = int((dims.sum() + 3) * 8)

    def active(voxel, level):
        return bool((voxel >= 0).all() and (voxel < dims).all()
                    and tuple(voxel >> level) in occupied[level])

    def voxel_entry(pos, direction, voxel):
        near, far = F(0), F(1e30)
        for axis in range(3):
            if direction[axis] != 0:
                a = F(F(F(voxel[axis]) - pos[axis]) / direction[axis])
                b = F(F(F(voxel[axis] + 1) - pos[axis]) / direction[axis])
                near, far = max(near, min(a, b)), min(far, max(a, b))
        return near if near <= far else None

    result = np.zeros((len(rays), 4), np.float32)
    for index, ray in enumerate(rays):
        pos = (ray[:3] - lo) / cell + F(.5)
        direction = ray[4:7]
        entry, end = F(0), F(1e30)
        rejected = False
        for axis in range(3):
            if direction[axis] == 0:
                if pos[axis] < 0 or pos[axis] >= F(dims[axis]):
                    rejected = True
                    break
            else:
                a = F(-pos[axis] / direction[axis])
                b = F(F(F(dims[axis]) - pos[axis]) / direction[axis])
                entry, end = max(entry, min(a, b)), min(end, max(a, b))
        if rejected or entry >= end or not direction.any():
            continue
        origins = np.zeros((7, 3), np.int64)
        exits = np.zeros(7, np.float32)
        level = levels
        exits[level] = F(end - EPS)
        state = State(pos, direction, (F(entry + EPS), end, F(0)))
        state.prepare((0, 0, 0), 1 << level)
        visits = 0
        hit = False
        hit_t = F(0)
        while visits < budget and level <= levels and state.t[0] < end:
            edge = 1 << level
            resolution = (dims + edge - 1) // edge if level == levels else np.full(3, 2)
            if (state.p < 0).any() or (state.p >= resolution).any():
                break
            visits += 1
            state.next()
            child = origins[level] + state.p * edge
            if active(child, level):
                if level == 1:
                    times = state.t.copy()
                    times[0] = F(times[0] + EPS)
                    leaf = State(pos, direction, times)
                    leaf.prepare(child, 1, leaf=True)
                    while visits < budget and (leaf.p >= 0).all() and (leaf.p < 2).all():
                        visits += 1
                        voxel = child + leaf.p
                        if active(voxel, 0):
                            candidate = voxel_entry(pos, direction, voxel)
                            if candidate is not None:
                                hit, hit_t = True, candidate
                                break
                        leaf.next()
                        leaf.step()
                    if hit:
                        break
                    state.step()
                else:
                    level -= 1
                    origins[level] = child
                    state.t[0] = F(state.t[0] + EPS)
                    exits[level] = F(state.t[1] - EPS)
                    state.prepare(child, 1 << level)
            else:
                state.step()
            while level <= levels and (state.t[0] > exits[level]
                    or (state.p < 0).any() or (level < levels and (state.p >= 2).any())):
                level += 1
                if level <= levels:
                    state.prepare(origins[level], 1 << level)
        exhausted = visits >= budget and level <= levels and state.t[0] < end and not hit
        result[index] = (F((hit_t if hit else min(state.t[0], end)) * cell),
                         visits, int(hit), 2 if exhausted else 0)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('--gpu', type=Path)
    args = parser.parse_args()
    with np.load(args.fixture) as fixture:
        result = reference(fixture)
    report = {'rays': len(result), 'hits': int(result[:, 2].sum()),
              'exhausted': int(np.count_nonzero(result[:, 3]))}
    if args.gpu:
        gpu = np.fromfile(args.gpu, np.float32).reshape(-1, 4)
        if gpu.shape != result.shape:
            raise ValueError('GPU output shape differs from fixture')
        both = (gpu[:, 2] != 0) & (result[:, 2] != 0)
        report.update(hitDifferences=int(np.count_nonzero(gpu[:, 2] != result[:, 2])),
                      maxHitDepthDifference=float(np.max(np.abs(gpu[both, 0] - result[both, 0]), initial=0)),
                      flagDifferences=int(np.count_nonzero(gpu[:, 3] != result[:, 3])))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
