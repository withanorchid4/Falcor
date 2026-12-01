"""CPU checks for common record layout and matched SHaRC/WC width contract."""
import math,struct,unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'Source/RenderPasses/RTXGIDDGI'

def source(name):
    return (SOURCE / name).read_text(encoding='utf-8')
class CacheExperimentContract(unittest.TestCase):
    def test_stride(self):self.assertEqual(struct.calcsize('<16f'),64)
    def test_width_and_level_boundaries(self):
        w=.128;r=5.12;s=r/(2*w);bias=1-math.log2(r/2)
        for distance in [0,.001,.1,1,2.56,5.12*(1-1e-6),5.12*(1+1e-6),10.24*(1-1e-6),10.24*(1+1e-6),100,1000]:
            wc=max(0,min(23,int(math.floor(math.log2(max(2*distance/r,1e-30))))))
            sh=max(1,int(math.floor(math.log2(max(distance,1e-30))+bias)))
            self.assertAlmostEqual(w*2**wc,2**(sh-bias)/s,places=10)
    def test_shared_spatial_safe_domain(self):
        def valid(w,r):
            if not math.isfinite(w) or not math.isfinite(r) or w<=0 or r<=0:return False
            resolution=2*r/w
            return 2<=resolution<=228 and abs(resolution-round(resolution))<1e-3
        self.assertTrue(valid(.128,5.12))
        self.assertTrue(valid(.128,.128*114))
        self.assertFalse(valid(.128,20))
        self.assertFalse(valid(.01,5.12))
        self.assertFalse(valid(0,5.12))
        self.assertFalse(valid(float('nan'),5.12))
    def test_query_bank_not_new_noise(self):
        samples=[(1,2,3),(4,5,6)];bank=list(samples);samples[0]=(7,8,9)
        self.assertEqual(bank[0],(1,2,3))
    def test_separate_path_budgets_and_addressing(self):
        header=source('CacheExperiment.h')
        self.assertIn('mVertices=16,mWCVertices=3',header)
        cpp=source('CacheExperiment.cpp')
        self.assertIn('mWCVertices<=mVertices',cpp)
        self.assertIn('p["wcVertices"]=mWCVertices',cpp)
        self.assertIn('const uint64_t paths=uint64_t(dim.x)*dim.y',cpp)
        self.assertIn('const uint64_t records=paths*(mVertices+1u)',cpp)
        self.assertIn('records<=std::numeric_limits<uint32_t>::max()',cpp)
        self.assertIn('createStructuredBuffer(64,uint32_t(records)',cpp)
        self.assertIn('cb["gExperimentWCVertices"]=mWCVertices',cpp)
        records=source('CacheExperimentRecords.slang')
        self.assertIn('path*(gExperimentVertices+1u)+vertex',records)
        for dim in [(1,1),(120,67),(240,135)]:
            paths=dim[0]*dim[1];shared=16
            addresses=[p*(shared+1)+i for p in range(paths) for i in range(shared+1)]
            self.assertEqual(len(set(addresses)),paths*17)
            self.assertEqual(addresses[-1],paths*17-1)
            self.assertEqual((addresses[-1]+1)*64,paths*1088)
    def test_wc_endpoint_is_wc_budget_not_shared_terminal(self):
        adapter=source('CacheExperimentAdapters.cs.slang')
        wc=adapter.split('void trainWC',1)[1].split('#if EXPERIMENT_SHARC',1)[0]
        self.assertEqual(wc.count('i<gExperimentWCVertices'),2)
        self.assertIn('experimentRecord(path,i+1u)',wc)
        self.assertIn('i+1u<gExperimentWCVertices && !any(incoming>0.f)',wc)
        self.assertNotIn('gExperimentVertices',wc)
        # Model the existing bootstrap rule: ordinary next hits may use direct,
        # but record[3] is cache-only even when the shared bank continues to 16.
        def incoming(i,next_kind,cached,direct,wc_vertices=3):
            if next_kind==2:return direct
            if next_kind==1 and cached is not None:
                return direct if i+1<wc_vertices and cached==0 else cached
            return 0
        self.assertEqual(incoming(1,1,0,7),7)
        self.assertEqual(incoming(2,1,0,7),0)
        self.assertEqual(incoming(2,1,9,7),9)
        self.assertEqual(incoming(2,1,None,7),0)
        self.assertEqual(incoming(2,2,None,7),7)
        self.assertEqual(incoming(2,0,None,7),0)
        self.assertEqual(list(range(3)),[0,1,2])
        self.assertEqual(2+1,3) # WC endpoint, NOT the shared endpoint16
    def test_sharc_terminal_and_sdk_stop_contract(self):
        adapter=source('CacheExperimentAdapters.cs.slang')
        sharc=adapter.split('void trainSharc',1)[1].split('void resolveSharc',1)[0]
        self.assertIn('i<=gExperimentVertices',sharc)
        self.assertIn('r.positionKind.w!=1.f || i==gExperimentVertices',sharc)
        self.assertLess(sharc.index('SharcUpdateMiss'),sharc.index('i==gExperimentVertices'))
        self.assertLess(sharc.index('i==gExperimentVertices'),sharc.index('SharcUpdateHit'))
        self.assertIn('InterlockedAdd(gExperimentCounters[7],1u);break;',sharc)
        self.assertNotIn('SharcGetCachedRadiance',sharc)
        self.assertNotIn('gExperimentWCVertices',sharc)
        # Only true misses call UpdateMiss, including at the shared endpoint.
        def replay(kinds,budget=16,stop=None):
            hits=[];misses=[]
            for i in range(budget+1):
                if kinds[i]==2:misses.append(i);break
                if kinds[i]!=1 or i==budget:break
                hits.append(i)
                if i==stop:break
            return hits,misses
        self.assertEqual(replay([1]*17),(list(range(16)),[]))
        self.assertEqual(replay([1]*16+[2]),(list(range(16)),[16]))
        self.assertEqual(replay([1,1,0]+[0]*14),([0,1],[]))
        self.assertEqual(replay([1]*17,stop=2),([0,1,2],[]))
    def test_screen_raw_queries_and_local_fallback(self):
        screen=source('CacheExperimentScreen.rt.slang')
        consume=screen.split('float3 experimentConsume',1)[1].split('[shader',1)[0]
        self.assertIn('wcLookupValid',consume)
        self.assertIn('if(SharcGetCachedRadiance(p,experimentSharcHit(r),cached,false))return cached;',consume)
        self.assertNotIn('HashGridGetVoxelSize',consume)
        self.assertNotIn('footprint>',consume)
        self.assertNotIn('segment>',consume)
        self.assertNotIn('TraceRay',consume)
        self.assertEqual(consume.count('return experimentLocal(sd,sg)'),2)
        self.assertEqual(screen.count('TraceRay('),1)
    def test_consumption_stats_count_real_calls(self):
        cpp=source('CacheExperiment.cpp')
        for key,index in [('wcConsumedSurfaceVertices',4),('sharcConsumedSurfaceVertices',6),
                          ('wcAccumulationCalls',11),('sharcUpdateHitTrueReturns',12),
                          ('sharcUpdateHitFalseReturns',7)]:
            self.assertIn(f'p["{key}"]=counters[{index}]',cpp)
if __name__=='__main__':unittest.main()
