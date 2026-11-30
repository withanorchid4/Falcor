"""Independent Python transcription of Godot debug 10-bit fixed-point stepping.
Validate exact GPU hit cells, query counts and occupancy textures, not float-DDA agreement.
"""
import json,hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'build/falcor-traversal/godot-aligned-1130/qa-v2'
DIMS=(17,9,13)
S=1024
MASKS=(8191,4095,1023)
def i32(x):
    return ((int(x)+2**31)%2**32)-2**31
def mul(a,b):
    return i32(a*b)>>10
def occupied(p,pattern):
    if any(p[a]<0 or p[a]>=DIMS[a] for a in range(3)): return False
    if pattern==1:return False
    if pattern==2:return True
    if pattern==3:return all(p[a]==DIMS[a]//2 for a in range(3))
    return (p[0]*17+p[1]*13+p[2]*7)%97==0
def trace(start,direction,pattern):
    d=[float(x) for x in direction]
    positive=[v>0 for v in d]; step=[int(x) for x in positive]
    sign=[(v>0)-(v<0) for v in d]
    df=[int(np.float32(v)*np.float32(S)) for v in d]
    zero=[abs(v)<float(np.float32(1/127)) for v in d]
    inv=[0 if zero[a] else int(np.float32(S)/np.float32(d[a])) for a in range(3)]
    pos=[int(np.float32(v)*np.float32(S)) for v in start]
    limits=[[(DIMS[a]*S-1)*step[a] for a in range(3)],None,None]
    level=0; visits=0
    while visits<(sum(DIMS)+3)*8:
        visits+=1
        if level==2:
            cell=tuple(x>>10 for x in pos)
            if occupied(cell,pattern):return (*cell,visits)
        else:
            shift=12 if level==1 else 13
            edge=4 if level==1 else 8
            corner=[(x>>shift)*edge for x in pos]
            nonempty=any(occupied((corner[0]+x,corner[1]+y,corner[2]+z),pattern) for z in range(edge) for y in range(edge) for x in range(edge))
            if nonempty:
                mask=MASKS[level]
                level+=1
                limits[level]=[pos[a]-(pos[a]&mask)+step[a]*(mask+1) for a in range(3)]
                continue
        mask=MASKS[level]
        diff=[mask*step[a]-(pos[a]&mask) for a in range(3)]
        tv=[2**31-1 if zero[a] else mul(diff[a],inv[a]) for a in range(3)]
        t=min(tv)
        pos=[i32(pos[a]+(diff[a]+sign[a] if tv[a]==t else mul(df[a],t))) for a in range(3)]
        while not all((pos[a]<limits[level][a])==positive[a] for a in range(3)):
            level-=1
            if level<0:return (-1,-1,-1,visits)
    return (-1,-1,-1,-(visits+1))
def wrapper(start,direction,pattern):
    # Unit cell/LO=0 adapter, independently evaluating the public wrapper contract.
    o=np.asarray(start,dtype=np.float32);d=np.asarray(direction,dtype=np.float32)
    lo=np.full(3,-.5,dtype=np.float32);hi=np.asarray(DIMS,dtype=np.float32)-.5
    entry=np.float32(0);end=np.float32(1e30)
    for a in range(3):
        if d[a]==0:
            if o[a]<lo[a] or o[a]>=hi[a]:return (0,0,0,0)
        else:
            aa=np.float32((lo[a]-o[a])/d[a]);bb=np.float32((hi[a]-o[a])/d[a])
            entry=max(entry,min(aa,bb));end=min(end,max(aa,bb))
    if entry>=end:return (0,0,0,0)
    grid=o+np.float32(.5);q=grid+d*entry
    if entry>0 or np.any(q<0) or np.any(q>=DIMS):q=np.clip(q,0,np.asarray(DIMS)-1/S).astype(np.float32)
    cell=trace(q,d,pattern);hit=cell[0]>=0;depth=entry
    if hit:
        near=np.float32(-1e30)
        for a in range(3):
            if d[a]!=0:
                face=np.float32(cell[a]+(1 if d[a]<0 else 0))
                near=max(near,np.float32((face-grid[a])/d[a]))
        depth=max(entry,near)
    return (depth,abs(cell[3])-1 if cell[3]<0 else cell[3],int(hit),2 if cell[3]<0 else 0)
def main():
    rays=np.fromfile(OUT/'rays.bin',np.float32).reshape(-1,8)
    records=[]
    for pattern in range(1,5):
        expected=np.asarray([wrapper(r[:3],r[4:7],pattern) if r[3] else trace(r[:3],r[4:7],pattern) for r in rays],dtype=np.float32)
        actual=np.fromfile(OUT/f'pattern-{pattern}.bin',np.float32).reshape(-1,4)
        bad=np.nonzero(np.any(~np.isclose(expected,actual,rtol=0,atol=1e-6),axis=1))[0]
        assert not len(bad),(pattern,len(bad),bad[:5],expected[bad[:5]],actual[bad[:5]])
        bs=tuple((v+3)//4 for v in DIMS)
        blocks=np.fromfile(OUT/f'blocks-{pattern}.bin',np.uint32).reshape(bs[2],bs[1],bs[0],2)
        for z in range(bs[2]):
            for y in range(bs[1]):
                for x in range(bs[0]):
                    mask=0
                    for dz in range(4):
                        for dy in range(4):
                            for dx in range(4):
                                if occupied((x*4+dx,y*4+dy,z*4+dz),pattern):mask|=1<<(dz*16+dy*4+dx)
                    assert int(blocks[z,y,x,0])==mask&0xffffffff
                    assert int(blocks[z,y,x,1])==mask>>32
        rs=tuple((v+7)//8 for v in DIMS)
        regions=np.fromfile(OUT/f'regions-{pattern}.bin',np.uint8).reshape(rs[2],rs[1],rs[0])
        for z in range(rs[2]):
            for y in range(rs[1]):
                for x in range(rs[0]):
                    value=any(occupied((x*8+dx,y*8+dy,z*8+dz),pattern) for dz in range(8) for dy in range(8) for dx in range(8))
                    assert int(regions[z,y,x])==int(value)
        core=rays[:,3]==0
        assert np.array_equal(expected[core],actual[core])
        records.append(dict(pattern=pattern,rays=len(rays),core_rays=int(core.sum()),wrapper_rays=int((~core).sum()),exact_hit_and_miss_cells_and_visits=True,wrapper_max_absolute_error=float(np.abs(expected[~core]-actual[~core]).max(initial=0)),texture_layout_exact=True,exhausted=int(np.count_nonzero(actual[core,3]<0))))
    sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'Source/RenderPasses/RayTraversalExperiment').iterdir() if p.is_file()}
    result=dict(passed=True,final_qa_source_sha256=sources,oracle='independent CPU Godot-debug default 10-bit transcription; signed low32 multiply; same single-volume contract',dimensions=DIMS,cases=records)
    (OUT/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('GODOT_HDDA_CPU_ORACLE_PASS',records)
if __name__=='__main__':main()
