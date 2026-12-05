"""Install isolated RTR texture/cone and optional stochastic-cache helpers.
Only touches runtime/shaders/RenderPasses/RTXGIDDGI under this diagnostic directory.
Run after generate_shaders.py / patch_host.py; repeat execution is idempotent.
"""
from pathlib import Path
import argparse
import shutil

ROOT = Path(__file__).resolve().parent
SHADERS = ROOT / 'runtime/shaders/RenderPasses/RTXGIDDGI'
MARKER = '// Diagnostic RTR stochastic address bridge.'

def patch_cache(source):
    if MARKER in source:
        return source
    old = 'bool kjLookup(float3 from, float3 p, float3 n, uint rank, bool precise, inout uint rng, out float3 value)'
    new = 'bool kjLookupImpl(float3 from, float3 p, float3 addressP, float3 n, uint rank, bool precise, inout uint rng, out float3 value)'
    assert source.count(old) == 1, 'Unexpected cache lookup definition'
    source = source.replace(old, new, 1)
    assert source.count('uint cell = kjCoord(p,n,cascade,coord);') == 1
    source = source.replace('uint cell = kjCoord(p,n,cascade,coord);', 'uint cell = kjCoord(addressP,n,cascade,coord);', 1)
    wrapper = r'''
// Diagnostic RTR stochastic address bridge.
// Original callers keep the exact same address and RNG consumption.
bool kjLookup(float3 from,float3 p,float3 n,uint rank,bool precise,inout uint rng,out float3 value)
{
    return kjLookupImpl(from,p,p,n,rank,precise,rng,value);
}
bool kjLookupStochastic(float3 from,float3 p,float3 n,uint rank,bool precise,inout uint rng,out float3 value)
{
    // Native lookup.hlsl x,y,z hash order; jitter changes only the grid address.
    float x=kjRandom(rng); float y=kjRandom(rng); float z=kjRandom(rng);
    uint initialCascade=kjCascade(p);
    if(gKjCommonScale!=0u && initialCascade>=12u) {value=0.f;return false;}
    float3 addressP=p+kjDiameter(initialCascade)*(float3(x,y,z)-.5f);
    // kjLookupImpl recomputes the final cascade after the jitter. Proposals use p.
    return kjLookupImpl(from,p,addressP,n,rank,precise,rng,value);
}
'''
    index=source.rfind('#endif')
    assert index>=0
    return source[:index]+wrapper+source[index:]

def patch_main(source):
    include='#include "KajiyaRTRTextureInputs.slang"'
    if include not in source:
        anchor='#include "UnifiedFinalGather.slang"'
        assert source.count(anchor)==1
        source=source.replace(anchor,anchor+'\n#if KAJIYA_RTDGI\n'+include+'\n#endif',1)
    # Keep unrelated camera pipelines unchanged when RTR is disabled.
    old='let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f), primaryMaterialHints());'
    replacement='''#if KAJIYA_RTDGI
        let material = gScene.materials.getMaterialInstance(sd, rtrPrimaryTextureSampler(pixel,gFrameDim), primaryMaterialHints());
#else
        '''+old+'''
#endif'''
    if 'rtrPrimaryTextureSampler(pixel,gFrameDim)' not in source:
        assert source.count(old)==1
        source=source.replace(old,replacement,1)
    return source

def patch_rtdgi(source):
    # Two primary sites have ShadingData sd: krtNormal and kjRtdgiBridge.
    source=source.replace('getMaterialInstance(sd, ExplicitLodTextureSampler(0.f), primaryMaterialHints())',
        'getMaterialInstance(sd, rtrPrimaryTextureSampler(sd,gKrtDim), primaryMaterialHints())')
    source=source.replace('getMaterialInstance(sd,ExplicitLodTextureSampler(0.f),primaryMaterialHints())',
        'getMaterialInstance(sd,rtrPrimaryTextureSampler(p,gKrtDim),primaryMaterialHints())')
    return source

def test_perspective_gradients():
    # CPU finite-difference check of the shader quotient-rule derivatives.
    cases = [((1.,1.,1.),(.2,.3)), ((.3,2.,7.),(.17,.61)), ((-1.,2.,4.),(.11,.19))]
    screens=((0.,0.),(130.,15.),(-20.,90.))
    uv=((.1,.3),(4.,-.5),(-1.,2.))
    e1=(screens[1][0],screens[1][1]);e2=(screens[2][0],screens[2][1])
    det=e1[0]*e2[1]-e1[1]*e2[0]
    bx=((e1[1]-e2[1])/det,e2[1]/det,-e1[1]/det)
    by=((e2[0]-e1[0])/det,-e2[0]/det,e1[0]/det)
    for w,xy in cases:
        lam=(1.-xy[0]-xy[1],xy[0],xy[1])
        def sample(offset,axis):
            terms=[(lam[i]+offset*axis[i])/w[i] for i in range(3)]
            return [sum(terms[i]*uv[i][c] for i in range(3))/sum(terms) for c in range(2)]
        value=sample(0.,bx)
        denom=sum(lam[i]/w[i] for i in range(3))
        for axis in (bx,by):
            derivative=[(sum(axis[i]/w[i]*uv[i][c] for i in range(3))-value[c]*sum(axis[i]/w[i] for i in range(3)))/denom for c in range(2)]
            hi=sample(1e-4,axis);lo=sample(-1e-4,axis)
            assert max(abs(derivative[c]-(hi[c]-lo[c])/2e-4) for c in range(2))<1e-7
    print('Perspective UV derivatives match central finite differences (three projection cases).')

def run():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    if args.self_test:
        test_perspective_gradients()
        for name,fn in [('KajiyaCache.slang',patch_cache),('RTXGIDDGI.rt.slang',patch_main),('KajiyaRTDGI.slang',patch_rtdgi)]:
            source=(SHADERS/name).read_text(encoding='utf-8-sig')
            result=fn(source)
            assert fn(result)==result, name+' is not idempotent'
        print('All three private shader patches are idempotent.')
        return
    assert ROOT.name=='kajiya-rtr-diagnostic'
    SHADERS.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(ROOT/'rtr_texture_inputs.slang',SHADERS/'KajiyaRTRTextureInputs.slang')
    for name,fn in [('KajiyaCache.slang',patch_cache),('RTXGIDDGI.rt.slang',patch_main),('KajiyaRTDGI.slang',patch_rtdgi)]:
        path=SHADERS/name
        source=path.read_text(encoding='utf-8-sig')
        result=fn(source)
        if result!=source:
            path.write_text(result,encoding='utf-8')
    print('Installed private RTR footprint and cache address helpers.')

if __name__=='__main__':
    run()
