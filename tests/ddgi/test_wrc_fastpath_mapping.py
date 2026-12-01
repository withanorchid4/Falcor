"""CPU reference checks for compact shader indexing and power-of-two wrap."""
import random
import unittest

class FastPathMapping(unittest.TestCase):
    def test_mask(self):
        rng=random.Random(27)
        for size in [64,256,262144,1048576]:
            for _ in range(10000):
                value=rng.randrange(2**32)
                self.assertEqual(value%size,value&(size-1))

    def test_wrapped_rays(self):
        for total,rays,start,count in [(384,256,383,64),(10648,256,10500,256),(1,32,0,1),(384,64,0,384)]:
            with self.subTest(total=total,rays=rays,start=start,count=count):
                ids=[((start+i//rays)%total)*rays+i%rays for i in range(count*rays)]
                expected={p*rays+ray for p in range(total) if (p-start+total)%total<count for ray in range(rays)}
                self.assertEqual(set(ids),expected)
                self.assertEqual(len(ids),len(expected))
                self.assertTrue(all(0<=i<total*rays for i in ids))

    def test_dispatch_2d_boundary(self):
        width=65535*64
        for count in [1,63,64,width-1,width,width+1,width*2+17]:
            height=(count+width-1)//width
            self.assertLessEqual(height,65535)
            for i in [0,count-1]:
                x,y=i%width,i//width
                self.assertEqual(x+y*width,i)
                self.assertLess(y,height)

if __name__=='__main__': unittest.main()
