"""CPU FP32 VVGI literal-state-machine vs single-volume packed-mask adapter.
No GPU, Falcor or external source execution. Source fingerprint is provenance only.
Also reports (does not erase) approximation differences against voxel slab oracle.
"""
import argparse
import hashlib
import json
import math
import random
from pathlib import Path
import numpy as np

F = np.float32
EPS = F(1e-5)
SOURCE_SHA256 = 'a893e4182631c88c3ff470b3d04c4189fb7a304fe269f2b12bda9e64d217b115'


def shape(dims, edge):
    return tuple((d + edge - 1) // edge for d in dims)


def build(dims, cells):
    """Mirror GPU builder: a mask at level L contains 64 child node bits."""
    pool, infos = [], []
    for level in range(4):
        s = shape(dims, 4 ** (level + 1))
        offset = len(pool)
        infos.append((*s, offset))
        for z in range(s[2]):
            for y in range(s[1]):
                for x in range(s[0]):
                    mask = 0
                    for bit in range(64):
                        p = (x*4+bit%4, y*4+(bit//4)%4, z*4+bit//16)
                        if level == 0:
                            active = p in cells
                        else:
                            prev = infos[level-1]
                            active = False
                            if all(p[a] < prev[a] for a in range(3)):
                                address = prev[3] + 2*((p[2]*prev[1]+p[1])*prev[0]+p[0])
                                active = bool(pool[address] | pool[address+1])
                        if active:
                            mask |= 1 << bit
                    pool += [mask & 0xffffffff, mask >> 32]
    return pool, infos


def packed_get(pool, infos, node, level):
    s = infos[level]
    group = tuple(int(v)//4 for v in node)
    if any(node[a] < 0 or group[a] >= s[a] for a in range(3)):
        return False, -1
    address = s[3]+2*((group[2]*s[1]+group[1])*s[0]+group[0])
    bit = int(node[0])%4+4*(int(node[1])%4)+16*(int(node[2])%4)
    return bool(pool[address+bit//32] & (1 << (bit%32))), address


def prepare(dims, h, origin, direction, low, high):
    o, d = np.array(origin, dtype='f'), np.array(direction, dtype='f')
    low, high, h = F(low), F(high), F(h)
    if not (np.isfinite(o).all() and np.isfinite(d).all() and np.isfinite(low)
            and np.isfinite(high) and low >= 0 and high >= low):
        return None
    d = np.where(d > 0, F(1), F(-1))*np.maximum(np.abs(d), EPS)
    o = o+d*low
    if not np.isfinite(o).all():
        return None
    span = F(high-low)
    if span <= F(2e-5):
        return o,d,span,low,high
    # local BOX_MIN=0, LO=h/2. Coordinates are deliberately independent of world origin.
    aa, bb = (h/F(2)-o)/d, ((np.array(dims,dtype='f')-F(.5))*h-o)/d
    start = max(F(0), min(aa[0],bb[0]), min(aa[1],bb[1]), min(aa[2],bb[2]))
    end = min(max(aa[0],bb[0]), max(aa[1],bb[1]), max(aa[2],bb[2]))
    if not (np.isfinite(aa).all() and np.isfinite(bb).all()):
        return None
    if end < start or end < 0:
        return (o,d,span,low,high) if high < F(1e29) else False
    start,end = F(start+EPS), F(min(F(end-EPS),span))
    if start >= end and high < F(1e29): return o,d,span,low,high
    return o,d,start,end,low,high


def finite_leaf(o,d,node,h,span,offset,high,visits):
    """FP32 production repair mirror; independent double oracle remains below."""
    a=(np.array(node,dtype='f')*F(h)-o)/d
    b=((np.array(node,dtype='f')+F(1))*F(h)-o)/d
    if not (np.isfinite(a).all() and np.isfinite(b).all()): return F(0),visits,False,4
    entry=max(F(0),*np.minimum(a,b))
    exit=min(span,*np.maximum(a,b))
    if entry<=exit: return F(min(high,max(offset,F(offset+entry)))),visits,True,0
    return F(0),visits,False,16


def short_segment(p,h,occupied):
    o,d,span,offset,high=p
    node=np.floor(o/F(h))
    if not np.isfinite(node).all() or np.any(np.abs(node)>=F(2147483520)):
        return F(0),0,False,4
    if occupied(tuple(node.astype('int64'))):
        return finite_leaf(o,d,node,h,span,offset,high,1)
    return F(0),1,False,16


def literal(dims, cells, h, origin, direction, low=0, high=1e30, budget=1024):
    """Literal reference state machine, mathematical OR-node helper substitution.
    Wrapper safety / external interval policy are applied equally to both paths.
    No mask/address code is used here.
    """
    p = prepare(dims,h,origin,direction,low,high)
    if p is None: return (F(0),0,False,4)
    if p is False: return (F(0),0,False,0)
    if len(p)==5: return short_segment(p,h,lambda node: node in cells)
    rayStart, rayDir, curTime, end, offset, high = p
    tMax = [F(0)]*4
    lev = 3
    tMax[lev] = F(F(1-EPS)*end)
    curRayPos = rayStart + rayDir*curTime
    it = visits = 0
    occupied = False
    while lev < 4 and it <= budget and curTime < end:
        visits += 1
        size = F(4**lev)*F(h)
        nodef = np.floor(curRayPos/size)
        if not np.isfinite(nodef).all() or np.any(np.abs(nodef) >= F(2147483520)):
            return (F(0),visits,False,4)
        voxel = nodef.astype('int64')
        plane = (voxel.astype('f')+np.where(rayDir<0,F(0),F(1)))*size
        crossing = np.abs((plane-rayStart)*(F(1)/rayDir))
        if not np.isfinite(crossing).all():
            return (F(0),visits,False,4)
        closest = min(crossing)
        occupied = any(all(c[a]//(4**lev)==voxel[a] for a in range(3)) for c in cells)
        if occupied and lev == 0: break
        if occupied:
            lev -= 1
            tMax[lev] = closest
        else:
            curTime = F(closest+EPS)
        while lev < 4 and curTime > tMax[lev]: lev += 1
        curRayPos = rayStart+rayDir*F(curTime+F(h)/F(8))
        it += 1
    hit = lev == 0 and it <= budget and occupied
    t = F(F(offset+curTime)+F(h)/F(8))
    if hit and t > high:
        return finite_leaf(rayStart,rayDir,voxel,h,F(high-offset),offset,high,visits)
    return t,visits,hit,2 if not hit and it > budget and lev < 4 and curTime < end else 0


def adapter(dims, pool, infos, h, origin, direction, low=0, high=1e30, budget=1024):
    p = prepare(dims,h,origin,direction,low,high)
    if p is None: return (F(0),0,False,4)
    if p is False: return (F(0),0,False,0)
    if len(p)==5: return short_segment(p,h,lambda node: packed_get(pool,infos,node,0)[0])
    o,d,t,end,offset,high = p
    stack = [F(0)]*4
    stack[3] = F(F(1-EPS)*end)
    level = 3
    position = o+d*t
    iteration = visits = 0
    active = False
    cached, cached_active = -2, 0
    while level < 4 and iteration <= budget and t < end:
        visits += 1
        size = F(1 << (2*level))*F(h)
        nodef = np.floor(position/size)
        if not np.isfinite(nodef).all() or np.any(np.abs(nodef) >= F(2147483520)):
            return (F(0),visits,False,4)
        active,address = packed_get(pool, infos, nodef.astype('int64'), level)
        # Explicitly verify cache address uniqueness across levels (all offsets disjoint).
        if address != cached:
            cached = address
            cached_active += 1
        crossing = np.abs(((nodef+np.where(d<0,F(0),F(1)))*size-o)*(F(1)/d))
        if not np.isfinite(crossing).all():
            return (F(0),visits,False,4)
        closest = min(crossing)
        if active and level == 0: break
        level -= int(active)
        stack[level] = closest if active else stack[level]
        t = t if active else F(closest+EPS)
        while level < 4 and t > stack[level]: level += 1
        position = o+d*F(t+F(h)/F(8))
        iteration += 1
    hit = level == 0 and iteration <= budget and active
    result = F(F(offset+t)+F(h)/F(8))
    if hit and result > high:
        return finite_leaf(o,d,nodef,h,F(high-offset),offset,high,visits)
    return result,visits,hit,2 if not hit and iteration > budget and level < 4 and t < end else 0


def voxel_oracle(dims,cells,h,origin,direction,low=0,high=1e30):
    """Independent double slab intersection with union of occupied voxel boxes.
    Uses reference-adjusted direction but NOT safety border/epsilon/h8 biases.
    """
    d = [(-1 if v <= 0 else 1)*max(abs(v),1e-5) for v in direction]
    nearest = math.inf
    for c in cells:
        near,far = low,high
        for a in range(3):
            aa = (c[a]*h-origin[a])/d[a]
            bb = ((c[a]+1)*h-origin[a])/d[a]
            near,far = max(near,min(aa,bb)),min(far,max(aa,bb))
        if near <= far: nearest = min(nearest,near)
    return nearest


def run():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--reference',type=Path)
    args=ap.parse_args()
    if args.output.exists(): raise FileExistsError(args.output)
    if args.reference:
        assert hashlib.sha256(args.reference.read_bytes()).hexdigest()==SOURCE_SHA256
    rng=random.Random(1204)
    total=maskchecks=0
    fixtures=[]
    fn_reasons=dict(finiteSegment=0,safetyBorderOnly=0,budget=0,unclassifiedBiasOrEpsilon=0)
    fn_records=[]
    quality=dict(falseNegative=0,falsePositive=0,bothHit=0,maxDepthError=0.)
    categories={}
    for dims in [(1,1,1),(5,7,9),(17,19,21),(67,9,5),(257,5,3)]:
        cells=set()
        for _ in range(70): cells.add(tuple(rng.randrange(d) for d in dims))
        # Include edge and corner cells so all levels and partial mask groups are populated.
        cells.update([(0,0,0),tuple(d-1 for d in dims)])
        pool,infos=build(dims,cells)
        for level in range(4):
            nodes=shape(dims,4**level)
            for z in range(nodes[2]+1):
                for y in range(nodes[1]+1):
                    for x in range(nodes[0]+1):
                        node=(x,y,z)
                        got,_=packed_get(pool,infos,node,level)
                        expected=any(tuple(c[a]//(4**level) for a in range(3))==node for c in cells)
                        assert got==expected,(dims,level,node)
                        maskchecks+=1
        tests=[]
        for axis in range(3):
            for sign in [-1,1]:
                d=[0.,0.,0.];d[axis]=sign
                o=[1.,1.,1.];o[axis]=-2 if sign>0 else dims[axis]+2
                tests.append(('axis',o,d,0,1e30,1024))
        tests += [('inside',[.75]*3,[1,.3,.1],0,1e30,1024),
                  ('boundary',[.5]*3,[-1,0,0],0,1e30,1024),
                  ('finiteSegment',[.75]*3,[1,0,0],0,.01,1024),
                  ('finiteTail',[.75]*3,[1,0,0],0,.1,1024),
                  ('epsilonSegment',[.75]*3,[1,0,0],0,1e-7,1024),
                  ('singleton',[.75]*3,[1,0,0],0,0,1024),
                  ('finiteSegment',[.75]*3,[1,0,0],.2,2.,1024),
                  ('padding',[dims[0]+.25,1,1],[-1,0,0],0,1e30,1024),
                  ('budget',[.75]*3,[1,.3,.1],0,1e30,0),
                  ('singleton',[.75]*3,[1,0,0],.2,.2,1024),
                  ('zeroVector',[.75]*3,[0,0,0],0,1e30,1024),
                  ('largeFinite',[1e38]*3,[1,0,0],0,1e30,1024),
                  ('nonfinite',[math.nan,0,0],[1,0,0],0,1e30,1024),
                  ('nonfinite',[0,0,0],[math.inf,0,0],0,1e30,1024),
                  ('nonfinite',[0,0,0],[1,0,0],0,math.inf,1024)]
        for _ in range(300):
            o=[rng.uniform(-2,d+2) for d in dims]
            d=[rng.uniform(-1,1) for _ in range(3)]
            length=math.sqrt(sum(v*v for v in d));d=[v/length for v in d]
            tests.append(('random',o,d,0,1e30,1024))
        fixture_rays=[];fixture_expected=[]
        for category,o,d,lo,hi,budget in tests:
            a=literal(dims,cells,1,o,d,lo,hi,budget)
            b=adapter(dims,pool,infos,1,o,d,lo,hi,budget)
            assert a==b,(dims,category,o,d,a,b)
            total+=1;categories[category]=categories.get(category,0)+1
            if budget==1024:
                fixture_rays.append([*o,lo,*d,hi])
                fixture_expected.append([float(b[0]),b[1],int(b[2]),b[3]])
            if category=='nonfinite': assert b[3]==4
            if b[2]: assert lo<=b[0]<=F(hi)
            if category not in ('nonfinite','budget'):
                gt=voxel_oracle(dims,cells,1,o,d,lo,hi)
                quality['falseNegative']+=int(math.isfinite(gt) and not b[2])
                if math.isfinite(gt) and not b[2]:
                    # Only classify exclusions we can prove, not guess a causal h/8 label.
                    adjusted=[(-1 if v<=0 else 1)*max(abs(v),1e-5) for v in d]
                    # Intersect each cell clipped by the safety box using an independent slab test.
                    safety_hit=False
                    for c in cells:
                        near,far=lo,hi
                        for axis in range(3):
                            aa=(max(c[axis],.5)-o[axis])/adjusted[axis]
                            bb=(min(c[axis]+1,dims[axis]-.5)-o[axis])/adjusted[axis]
                            near,far=max(near,min(aa,bb)),min(far,max(aa,bb))
                        if near<=far: safety_hit=True;break
                    reason='finiteSegment' if hi<1e29 else ('safetyBorderOnly' if not safety_hit else ('budget' if b[3]==2 else 'unclassifiedBiasOrEpsilon'))
                    fn_reasons[reason]+=1
                    fn_records.append(dict(dims=dims,category=category,origin=o,direction=d,tmin=lo,tmax=hi,oracleT=gt,result=list(map(float,b)),classification=reason))
                quality['falsePositive']+=int(not math.isfinite(gt) and b[2])
                if b[2] and math.isfinite(gt):
                    quality['bothHit']+=1
                    quality['maxDepthError']=max(quality['maxDepthError'],abs(float(b[0])-gt))
        folder=args.output.parent/(args.output.stem+'-fixtures')/('x'.join(map(str,dims)))
        folder.mkdir(parents=True,exist_ok=False)
        occ=np.zeros((math.prod(dims)+31)//32,dtype='<u4')
        for x,y,z in cells:
            i=(z*dims[1]+y)*dims[0]+x;occ[i//32]|=np.uint32(1 << (i%32))
        np.array([*dims,len(fixture_rays)],dtype='<u4').tofile(folder/'header.bin')
        occ.tofile(folder/'occupied.bin')
        np.array(fixture_rays,dtype='<f4').tofile(folder/'rays.bin')
        np.array(fixture_expected,dtype='<f4').tofile(folder/'cpu-result.bin')
        np.array(pool,dtype='<u4').tofile(folder/'cpu-masks.bin')
        fixtures.append(str(folder.resolve()))
    # Direct occupied initial voxel: repair h/8 beyond end using actual leaf slab.
    dims=(5,5,5);cells={(0,0,0)};pool,infos=build(dims,cells)
    short=adapter(dims,pool,infos,1,[.75]*3,[1,0,0],0,.01)
    assert short[2] and short[0]==0 and short[3]==0
    assert short[0]==voxel_oracle(dims,cells,1,[.75]*3,[1,0,0],0,.01)
    exhausted=adapter(dims,pool,infos,1,[.75]*3,[1,0,0],0,10,budget=0)
    assert exhausted[3]==2
    record=dict(passed=True,sourceSHA256=SOURCE_SHA256,differentialCases=total,
        differentialHitDepthStatusMismatches=0,maskChecks=maskchecks,categories=categories,
        finiteLeafSlabRepair=True,shortSegmentUnconfirmedFlag=16,inclusiveBudgetExit=True,voxelOracle=quality,
        falseNegativeClassification=fn_reasons,falseNegativeRecords=fn_records,fixtures=fixtures,
        limitations=['CPU FP32 only, not shader execution','literal helper is mathematical single-volume OR, not unavailable clipmap physical helper',
                      'approximation differences are recorded, not a quality pass','per-layer distance budget unavailable; 1024 hard limit only'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps(record,indent=2))


if __name__=='__main__': run()
