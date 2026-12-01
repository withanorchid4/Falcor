"""Small deterministic model checks for WorldCache invariants (not GPU tests)."""
import unittest
class WorldCacheUpgradeTests(unittest.TestCase):
    def test_parent_signed_floor(self):
        for x in range(-100,101):
            # Shader's subtraction makes division exact, including negative odd cells.
            self.assertEqual((x-(x&1))//2, x//2)
    def test_hole_does_not_hide_existing_key(self):
        table=[None,'B',None,None]
        def insert(key):
            for i,v in enumerate(table):
                if v==key:return i
            for i,v in enumerate(table):
                if v is None:table[i]=key;return i
        self.assertEqual(insert('B'),1)
        self.assertEqual(table.count('B'),1)
    def test_parent_eviction_after_resolve(self):
        parent={'history':16,'lighting':4.,'age':63,'state':2}
        snapshot=dict(parent)
        parent['age']+=1
        child=(snapshot['lighting']*16+2.)/17
        if parent['age']>=64:parent['state']=0
        self.assertEqual(parent['state'],0)
        self.assertAlmostEqual(child,66/17)
    def test_clamp_before_albedo(self):
        cap=10.;direct=1000.;albedo=.01
        self.assertAlmostEqual(albedo*min(direct,cap),.1)
    def test_fallback_count(self):
        direct_a=2.;direct_b=5.;rho=.4
        # A direct contributes one count; B's direct is returned with zero count.
        sums=direct_a+rho*direct_b;count=1+0
        self.assertEqual(sums/count,4.)
if __name__=='__main__':unittest.main()
