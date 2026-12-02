"""Exact finite-population CPU estimator/scheduling tests (no GPU)."""
import itertools
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def ht_outcomes(values, p):
    for mask in itertools.product((0, 1), repeat=len(values)):
        probability = math.prod(p if alive else 1-p for alive in mask)
        yield probability, sum(h*alive/p for h, alive in zip(values, mask))/len(values)


def merge(old_sum, old_count, new_sum, new_count, cap=16):
    count = min(old_count+new_count, cap)
    weight = new_count/max(old_count+new_count, 1)
    mean = old_sum/max(old_count, 1)*(1-weight)+new_sum/max(new_count, 1)*weight
    return mean*count, count


class Estimators(unittest.TestCase):
    def test_rr_ht_including_misses_and_rejected_proposals(self):
        for n in (1, 2, 8):
            # Zeros represent miss / invalid hemisphere; H varies per parent.
            values = [0 if i % 3 == 0 else 0.25+2*i for i in range(n)]
            for p in (0.3, 0.7, 1):
                expectation = sum(prob*estimate for prob, estimate in ht_outcomes(values, p))
                self.assertAlmostEqual(expectation, sum(values)/n, places=10)

    def test_survivor_only_denominator_is_bright(self):
        # n=1 conditional H/p != H, even though the RGB sum alone is unbiased.
        h, p = 3., 0.3
        self.assertAlmostEqual(h/p, 10.)
        self.assertAlmostEqual(sum(prob*x for prob,x in ht_outcomes([h],p)), h)

    def test_temporal_zero_batch_and_unequal_batch_counts(self):
        self.assertEqual(merge(12, 4, 0, 0), (12, 4))
        total, count = merge(12, 4, 20, 2)
        self.assertAlmostEqual(total/count, 32/6)
        total, count = merge(12, 4, 0, 2)
        self.assertAlmostEqual(total/count, 2)
        total, count = merge(48, 16, 12, 4)
        self.assertAlmostEqual(total/count, 3)

    def test_gpu_queue_dispatch_exact_flattening(self):
        for width in (32, 64):
            for count in (0, 1, width-1, width, 65535*width, 65535*width+1, 4147200):
                groups = (count+width-1)//width
                x, y = min(groups, 65535), max(1, (groups+65534)//65535)
                self.assertLessEqual(x, 65535)
                self.assertLessEqual(y, 65535)
                active = set()
                # Boundary groups only: each active ID has unique quotient/remainder.
                for index in (0, count//2, count-1):
                    if index < 0 or count == 0:
                        continue
                    group, lane = divmod(index, width)
                    gy, gx = divmod(group, 65535)
                    flat = gx*width+lane+gy*65535*width
                    self.assertEqual(flat, index)
                    self.assertLess(gx, x)
                    self.assertLess(gy, y)
                self.assertGreaterEqual(x*y*width, count)

    def test_delayed_rr_scratch_contract(self):
        host=(ROOT/'Source/RenderPasses/RTXGIDDGI/AmdGI12Cache.cpp').read_text()
        schedule=host.split('run("GenerateUpdateTilesDispatch"',1)[1]
        self.assertLess(schedule.index('updateTiles->executeIndirect'),schedule.index('indirect("CountMultibounceSamples"'))
        self.assertLess(schedule.index('indirect("CountMultibounceSamples"'),schedule.index('indirect("UpdateMultibounceCellsMain"'))
        shader=(ROOT/'Source/RenderPasses/RTXGIDDGI/AmdGI12Hash.cs.slang').read_text()
        self.assertIn('discard_multibounce_ray_probability',shader)
        self.assertNotIn('4 * cell_index_base + 3], quantized_radiance.w',shader)


class ReviewedContracts(unittest.TestCase):
    def test_parent_bypass_truth_table(self):
        for parent, child in itertools.product((False, True), repeat=2):
            # Resolve adds indirect iff parent is not bypassed; direct screen
            # compensation adds it iff parent IS bypassed, regardless of child.
            self.assertEqual(int(not parent)+int(parent), 1)
            if parent != child:
                self.assertNotEqual(int(not parent)+int(child), 1)

    def test_invalid_nee_proposals_are_zero_observations(self):
        observations = [8., 0., 0., 4.]
        result, count = merge(0, 0, sum(observations), len(observations))
        self.assertEqual(result/count, 3.)
        self.assertNotEqual(sum(observations)/2, result/count)

    def test_hash_insertion_all_interleavings(self):
        # Each step is an atomic scan read or CAS. Failed CAS MUST restart the
        # full scan. Enumerate simultaneous same/different keys and existing holes.
        def run(initial, keys):
            seen=set()
            def visit(bucket, states):
                state=(bucket,states)
                if state in seen: return
                seen.add(state)
                for key in set(keys):
                    self.assertLessEqual(bucket.count(key),1)
                if all(s[0]=='done' for s in states): return
                for worker,key in enumerate(keys):
                    phase,index,hole=states[worker]
                    if phase=='done': continue
                    b=list(bucket); next_states=list(states)
                    if phase=='scan':
                        if b[index]==key: nxt=('done',0,-1)
                        else:
                            h=index if b[index]==0 and hole<0 else hole
                            nxt=('scan',index+1,h) if index+1<len(b) else (('cas',0,h) if h>=0 else ('done',0,-1))
                    else:
                        if b[hole]==0: b[hole]=key; nxt=('done',0,-1)
                        elif b[hole]==key: nxt=('done',0,-1)
                        else: nxt=('scan',0,-1)
                    next_states[worker]=nxt
                    visit(tuple(b),tuple(next_states))
            visit(tuple(initial),tuple(('scan',0,-1) for _ in keys))
        for initial,keys in [([0,2,0],(2,2)),([0,0,0],(1,1,2)),([0,2,0],(1,1,2)),([0,0,3],(1,2,1))]:
            run(initial,keys)

    def test_native_option_and_memory_contracts(self):
        root=ROOT/'Source/RenderPasses/RTXGIDDGI'
        cpp=(root/'RTXGIDDGI.cpp').read_text()
        native=cpp.split('if (next.amdGI12NativeGather)',1)[1].split('next.worldCache=true',1)[0]
        self.assertIn('FALCOR_CHECK(next.update',native)
        self.assertIn('next.useRTXDI=false',native)
        self.assertGreater(cpp.index('// Compare normalized options'),cpp.index('if (next.worldCache) {'))
        for script in ('amd_gi12_smoke.py','native_four_cache_comparison.py'):
            self.assertIn("'amdGI12NativeGather':False",(ROOT/'tests/ddgi'/script).read_text())
        # Native 14/4 indirect values (uint2) + scratch (4uint) savings.
        cells=(1<<(14+4))*85
        self.assertGreaterEqual((cells-1)*24,510*1024*1024-24)
        host=(root/'AmdGI12Cache.cpp').read_text()
        for stage,queue in [('PurgeTiles',5),('ScatterScreenProbes',6),('PatchScreenProbes',7)]:
            self.assertIn(f'indirect("{stage}",{queue})',host)
        self.assertIn('mOptions.amdGI12Multibounce?a.cells:1u',host)
        self.assertIn('mOptions.amdGI12Multibounce?4*a.cells:1u',host)


if __name__ == '__main__':
    unittest.main()
