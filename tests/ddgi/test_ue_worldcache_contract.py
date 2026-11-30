"""Pure CPU contract checks transcribed from pinned UE shaders, not GPU proof.
Reference: UE f914da43, WorldCacheSampling/Update, Hash, PackUnpack.
No immutable-parent oracle: official Update deliberately stays in-place.
"""
import math, unittest
MASK=0xffffffff
def packed(cell,level,face):
    return (cell[0]&255)|((cell[1]&255)<<8)|((cell[2]&255)<<16)|(level<<24)|(face<<29)
def level(distance,radius=5.12):
    return int(max(0,min(23,math.log2(max(2*distance/radius,1e-30)))))
def offset(component,origin):
    x=(component-origin)&255
    return x-256 if x>=128 else x
def parent_component(component,origin):
    return (((origin+offset(component,origin))&MASK)>>1)&255
def xxhash(key):
    h=(key+374761393)&MASK
    h=668265263*((h<<17)|(h>>15))&MASK
    h=2246822519*(h^(h>>15))&MASK
    h=3266489917*(h^(h>>13))&MASK
    return (h^(h>>16))&MASK
class OfficialWorldCacheContract(unittest.TestCase):
    def test_scale_boundaries(self):
        r=5.12
        self.assertEqual([level(d) for d in [0,r/2,r*(1-1e-8),r,r*2,r*4]],[0,0,0,1,2,3])
        self.assertAlmostEqual(2*r/80,.128)
    def test_key_layout(self):
        self.assertEqual(packed((0,0,0),0,1),0x20000000)
        self.assertEqual(packed((-1,-2,-3),23,6),0xd7fdfeff)
        for face in range(1,7):self.assertNotEqual(packed((0,0,0),0,face),0)
    def test_wrapped_parent(self):
        for x in range(-1000,1001):
            origin=x+17
            self.assertEqual(parent_component(x&255,origin&MASK),(x//2)&255)
    def test_range(self):
        limit=80//2+1+8
        self.assertEqual(limit,49)
        for x in [-50,-49,49,50]:self.assertEqual(abs(offset(x&255,0))>limit,abs(x)>49)
    def test_hash_stays_uint(self):
        for key in [0,1,0xffffffff,0x20000000,0xd7fdfeff]:
            self.assertTrue(0<=xxhash(key)<=MASK)
            self.assertTrue((xxhash(key)>>12)<1<<20)
    def test_once_quantized_vertex(self):
        # One complete sample is quantized once, not its two components separately.
        q=lambda x:int(max(x*1000+.5,0))
        self.assertEqual(q(.0003+.0003),1)
        self.assertEqual(q(.0003)+q(.0003),0)
    def test_separate_clamp(self):
        clamp=lambda x,m:min(x,m)
        self.assertEqual(clamp(40,40)+clamp(40,40),80)
        self.assertEqual(clamp(10,0),0)
    def test_vertex_budget(self):
        for b,expected in [(1,(1,False)),(2,(1,True)),(3,(2,True)),(8,(7,True))]:
            v=max(b-1,1);self.assertEqual((v,b>v),expected)
    def test_atlas_limit(self):
        for height in [1080,2160,2400,4681,16384]:
            for vertices in range(1,8):
                max_height=16384//vertices
                down=max(1,(height+max_height-1)//max_height)
                self.assertLessEqual(((height+down-1)//down)*vertices,16384)
    def test_unsigned_snorm_center(self):
        self.assertEqual(32767|(32767<<16),0x7fff7fff)
if __name__=='__main__':unittest.main()
