// SPDX-License-Identifier: MIT
// Experiment-only fixed-grid transcription of GlobalBDF::Field builder.
// Production Field/checks remain untouched. Grid comes from r1 ORIGINAL closed set.
#pragma once
inline std::unique_ptr<GlobalBDF::Field> buildSponzaFixedField(const GlobalBDF::Mesh&mesh,const GlobalBDF::Mesh&original){
    using namespace GlobalBDF;
    // Field has no empty constructor. Initialize a validated, resolved unit cube,
    // then overwrite ALL grid/node state below; none of its values enter queries.
    std::vector<Triangle>seed;OpenCPU::box(seed,{-1,-1,-1},{1,1,1});Mesh seedMesh(seed);auto result=std::make_unique<Field>(seedMesh,16);Field&f=*result;
    f.n=128;V extent=original.bounds.hi-original.bounds.lo;f.h=std::max({extent.x,extent.y,extent.z})/(f.n-9);f.lo=original.bounds.lo-V{4*f.h,4*f.h,4*f.h};
    f.corrected=0;f.missing=0;f.maxHalfError=0;size_t count=size_t(f.n)*f.n*f.n;f.sdf.assign(count,0);f.bdf.assign(count,0);std::vector<float>values(count);std::vector<uint8_t>resolved(mesh.componentBounds.size());
    V far=f.lo+V{double(f.n-1),double(f.n-1),double(f.n-1)}*f.h;
    if(std::max(surfaceRoundoffTolerance(original,f.lo),surfaceRoundoffTolerance(original,far))>f.h*1e-8)throw std::runtime_error("fixed coordinates too far from origin");
    for(uint32_t z=0;z<f.n;z++)for(uint32_t y=0;y<f.n;y++)for(uint32_t x=0;x<f.n;x++){size_t i=f.index(x,y,z);V p=f.point(x,y,z);double d=mesh.nearest(p,0,false);bool surface=d<=surfaceRoundoffTolerance(original,p);bool in=!surface&&mesh.inside(p);if(surface)d=0;values[i]=float(in?-d:d);f.sdf[i]=half(values[i]);
        if(in&&d>f.h*1e-8)for(size_t c=0;c<mesh.componentBounds.size();c++){auto&b=mesh.componentBounds[c];if(p.x>=b.lo.x&&p.x<=b.hi.x&&p.y>=b.lo.y&&p.y<=b.hi.y&&p.z>=b.lo.z&&p.z<=b.hi.z)resolved[c]=1;}
        double b=surface?0:(in?-d:mesh.nearest(p,f.h,true));if(b>=1e149){f.missing++;b=d;}f.bdf[i]=half(float(b));f.maxHalfError=std::max(f.maxHalfError,std::abs(double(unhalf(f.bdf[i]))-b));}
    for(uint32_t z=0;z<f.n;z++)for(uint32_t y=0;y<f.n;y++)for(uint32_t x=0;x<f.n;x++){bool near=false;for(int dz=-2;dz<=2&&!near;dz++)for(int dy=-2;dy<=2&&!near;dy++)for(int dx=-2;dx<=2;dx++){int a=int(x)+dx,b=int(y)+dy,c=int(z)+dz;if(a>=0&&b>=0&&c>=0&&a<int(f.n)&&b<int(f.n)&&c<int(f.n)&&values[f.index(a,b,c)]<=0){near=true;break;}}if(near){size_t i=f.index(x,y,z);f.bdf[i]=f.sdf[i];f.corrected++;}}
    if(std::any_of(resolved.begin(),resolved.end(),[](uint8_t v){return v==0;}))throw std::runtime_error("fixed grid unresolved thin component: no interior grid sample");return result;
}
