// SPDX-License-Identifier: MIT
// Independent implementation of Ban/Balint/Valasek, GRAPP 2025, DOI 10.5220/0013251700003912.
// No paper/repository source code copied. CPU reference builder; static, closed outward meshes only.
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <map>
#include <numeric>
#include <stdexcept>
#include <vector>
#include <functional>

namespace GlobalBDF {
struct V { double x=0,y=0,z=0; double operator[](int i) const { return i==0?x:i==1?y:z; } };
inline V operator+(V a,V b){return {a.x+b.x,a.y+b.y,a.z+b.z};}
inline V operator-(V a,V b){return {a.x-b.x,a.y-b.y,a.z-b.z};}
inline V operator*(V a,double s){return {a.x*s,a.y*s,a.z*s};}
inline double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
inline V cross(V a,V b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
inline double length(V a){return std::sqrt(dot(a,a));}
inline V vmin(V a,V b){return {std::min(a.x,b.x),std::min(a.y,b.y),std::min(a.z,b.z)};}
inline V vmax(V a,V b){return {std::max(a.x,b.x),std::max(a.y,b.y),std::max(a.z,b.z)};}
struct Triangle { V a,b,c,n; };
inline double distance2(V p,const Triangle& t) {
    V ab=t.b-t.a,ac=t.c-t.a,ap=p-t.a; double d1=dot(ab,ap),d2=dot(ac,ap);
    if(d1<=0&&d2<=0)return dot(ap,ap);
    V bp=p-t.b;double d3=dot(ab,bp),d4=dot(ac,bp);if(d3>=0&&d4<=d3)return dot(bp,bp);
    double vc=d1*d4-d3*d2;if(vc<=0&&d1>=0&&d3<=0){V q=ap-ab*(d1/(d1-d3));return dot(q,q);}
    V cp=p-t.c;double d5=dot(ab,cp),d6=dot(ac,cp);if(d6>=0&&d5<=d6)return dot(cp,cp);
    double vb=d5*d2-d1*d6;if(vb<=0&&d2>=0&&d6<=0){V q=ap-ac*(d2/(d2-d6));return dot(q,q);}
    double va=d3*d6-d5*d4;if(va<=0&&d4-d3>=0&&d5-d6>=0){V q=bp-(t.c-t.b)*((d4-d3)/((d4-d3)+(d5-d6)));return dot(q,q);}
    double inv=1/(va+vb+vc);V q=ap-ab*(vb*inv)-ac*(vc*inv);return dot(q,q);
}
struct Box { V lo={1e300,1e300,1e300},hi={-1e300,-1e300,-1e300}; void add(V p){lo=vmin(lo,p);hi=vmax(hi,p);} };
inline double distance2(V p,Box b){V q=vmax(b.lo-p,vmax(p-b.hi,{0,0,0}));return dot(q,q);}
inline bool rayBox(V o,V d,Box b,double& lo,double& hi){
    for(int k=0;k<3;k++){if(std::abs(d[k])<1e-30){if(o[k]<b.lo[k]||o[k]>b.hi[k])return false;}
        else{double a=(b.lo[k]-o[k])/d[k],c=(b.hi[k]-o[k])/d[k];if(a>c)std::swap(a,c);lo=std::max(lo,a);hi=std::min(hi,c);if(lo>hi)return false;}}return true;
}
inline bool rayTriangle(V o,V d,const Triangle&t,double& hit,bool& edge){
    V e1=t.b-t.a,e2=t.c-t.a,p=cross(d,e2);double det=dot(e1,p);if(std::abs(det)<1e-14*length(e1)*length(e2))return false;
    double inv=1/det;V s=o-t.a;double u=dot(s,p)*inv;V q=cross(s,e1);double v=dot(d,q)*inv;hit=dot(e2,q)*inv;
    if(u<0||v<0||u+v>1||hit<=0)return false;edge=std::min(u,std::min(v,1-u-v))<1e-9;return true;
}
// Explicit IEEE binary16 round-to-nearest-even. Nonfinite/overflow are rejected, not saturated.
inline uint16_t half(float value){uint32_t u;std::memcpy(&u,&value,4);uint32_t s=(u>>16)&0x8000u,m=u&0x7fffffu;int e=int((u>>23)&255)-127+15;
    if(!std::isfinite(value)||e>=31)throw std::runtime_error("R16F range exceeded");
    if(e<=0){if(e < -10)return uint16_t(s);m|=0x800000u;int sh=14-e;uint32_t a=m>>sh,r=m&((1u<<sh)-1),mid=1u<<(sh-1);return uint16_t(s+a+(r>mid||(r==mid&&(a&1))));}
    uint32_t a=(uint32_t(e)<<10)|(m>>13),r=m&8191;uint32_t rounded=a+(r>4096||(r==4096&&(a&1)));
    if(rounded>=0x7c00u)throw std::runtime_error("R16F rounding overflow");return uint16_t(s|rounded);
}
inline float unhalf(uint16_t h){if((h&0x7c00)==0x7c00)return (h&1023)?std::numeric_limits<float>::quiet_NaN():((h&0x8000)?-std::numeric_limits<float>::infinity():std::numeric_limits<float>::infinity());double v=(h&0x7c00)?std::ldexp(1.0+double(h&1023)/1024,int((h>>10)&31)-15):std::ldexp(double(h&1023),-24);return float((h&0x8000)?-v:v);}
struct Mesh {
    struct Node {Box box;uint32_t begin=0,end=0,left=0,right=0;};
    std::vector<Triangle> triangles;std::vector<uint32_t> order;std::vector<Node> nodes;Box bounds;
    std::vector<Box> componentBounds;
    uint32_t build(uint32_t a,uint32_t b){uint32_t id=uint32_t(nodes.size());nodes.push_back({});Box box,centers;
        for(uint32_t i=a;i<b;i++){auto&t=triangles[order[i]];box.add(t.a);box.add(t.b);box.add(t.c);centers.add((t.a+t.b+t.c)*(1.0/3));}
        nodes[id].box=box;nodes[id].begin=a;nodes[id].end=b;
        if(b-a>8){V ext=centers.hi-centers.lo;int axis=ext.y>ext.x?1:0;if(ext.z>ext[axis])axis=2;uint32_t mid=a+(b-a)/2;
            std::nth_element(order.begin()+a,order.begin()+mid,order.begin()+b,[&](uint32_t i,uint32_t j){auto&x=triangles[i];auto&y=triangles[j];return (x.a[axis]+x.b[axis]+x.c[axis])<(y.a[axis]+y.b[axis]+y.c[axis]);});
            uint32_t l=build(a,mid),r=build(mid,b);nodes[id].left=l;nodes[id].right=r;}return id;}
    explicit Mesh(std::vector<Triangle> input):triangles(std::move(input)){
        if(triangles.empty()||triangles.size()>20000)throw std::runtime_error("global field supports 1..20000 static triangles");
        using Key=std::array<double,3>;std::map<Key,uint32_t> verts;std::map<std::pair<uint32_t,uint32_t>,std::pair<uint32_t,int>> edges;
        double signedVolume=0;
        std::vector<std::array<uint32_t,3>> triangleVertices;
        std::map<uint32_t,std::vector<uint32_t>> incident;
        for(auto&t:triangles){uint32_t ids[3];V ps[3]={t.a,t.b,t.c};for(int k=0;k<3;k++){V p=ps[k];if(!std::isfinite(p.x)||!std::isfinite(p.y)||!std::isfinite(p.z))throw std::runtime_error("nonfinite geometry");bounds.add(p);auto it=verts.emplace(Key{p.x,p.y,p.z},uint32_t(verts.size()));ids[k]=it.first->second;}
            uint32_t tid=uint32_t(triangleVertices.size());triangleVertices.push_back({ids[0],ids[1],ids[2]});for(auto id:ids)incident[id].push_back(tid);
            t.n=cross(t.b-t.a,t.c-t.a);double nl=length(t.n);if(nl<=1e-20)throw std::runtime_error("degenerate triangle unsupported");t.n=t.n*(1/nl);
            signedVolume+=dot(t.a,cross(t.b,t.c))/6;
            for(int k=0;k<3;k++){uint32_t a=ids[k],b=ids[(k+1)%3];auto& e=edges[{std::min(a,b),std::max(a,b)}];e.first++;e.second+=a<b?1:-1;}}
        for(auto&e:edges)if(e.second.first!=2||e.second.second!=0)throw std::runtime_error("open/nonmanifold/inconsistent winding unsupported (exact world-position weld)");
        if(!(signedVolume>0))throw std::runtime_error("inward/zero-volume mesh unsupported");
        std::vector<uint8_t> seen(triangles.size());
        for(uint32_t seed=0;seed<triangles.size();seed++)if(!seen[seed]){Box component;double volume=0;std::vector<uint32_t> pending{seed};seen[seed]=1;
            std::vector<uint32_t> members;
            while(!pending.empty()){uint32_t id=pending.back();pending.pop_back();members.push_back(id);auto&t=triangles[id];component.add(t.a);component.add(t.b);component.add(t.c);
                for(uint32_t vertex:triangleVertices[id])for(uint32_t adjacent:incident[vertex])if(!seen[adjacent]){seen[adjacent]=1;pending.push_back(adjacent);}}
            // Fixed reference avoids translation-sensitive origin volume cancellation.
            volume=0;for(uint32_t id:members){auto&t=triangles[id];volume+=dot(t.a-component.lo,cross(t.b-component.lo,t.c-component.lo))/6;}
            if(!(volume>0))throw std::runtime_error("inward/zero-volume component unsupported");
            for(auto&other:componentBounds)if(component.lo.x<=other.hi.x&&component.hi.x>=other.lo.x&&component.lo.y<=other.hi.y&&component.hi.y>=other.lo.y&&component.lo.z<=other.hi.z&&component.hi.z>=other.lo.z)throw std::runtime_error("overlapping component AABBs unsupported (including nested solids)");
            componentBounds.push_back(component);
        }
        order.resize(triangles.size());std::iota(order.begin(),order.end(),0);build(0,uint32_t(order.size()));
    }
    double nearest(V p,double support,bool backface) const {double best=1e300;std::vector<uint32_t> stack{0};while(!stack.empty()){auto&n=nodes[stack.back()];stack.pop_back();if(distance2(p,n.box)>best)continue;
        if(n.left){stack.push_back(n.left);stack.push_back(n.right);}else for(uint32_t i=n.begin;i<n.end;i++){auto&t=triangles[order[i]];
            // Eq.12: eligibility at the corner of the full trilinear influence box.
            if(backface&&dot(t.a-p,t.n)+support*(std::abs(t.n.x)+std::abs(t.n.y)+std::abs(t.n.z))<0)continue;
            best=std::min(best,distance2(p,t));}}return std::sqrt(best);}
    double firstHit(V o,V d,double low,double high)const {double best=high;bool found=false;std::vector<uint32_t>stack{0};while(!stack.empty()){auto&n=nodes[stack.back()];stack.pop_back();double a=low,b=best;if(!rayBox(o,d,n.box,a,b))continue;
        if(n.left){stack.push_back(n.left);stack.push_back(n.right);}else for(uint32_t i=n.begin;i<n.end;i++){double t;bool edge=false;if(rayTriangle(o,d,triangles[order[i]],t,edge)&&t>=low&&t<=best){best=t;found=true;}}}return found?best:-1;}
    bool inside(V p)const {const V directions[]={{1,.371390676354,.52910318378},{.21913283,1,.61782912},{.7328312,.1938229,1}};
        for(V d:directions){uint32_t count=0;bool ambiguous=false;std::vector<uint32_t>stack{0};while(!stack.empty()){auto&n=nodes[stack.back()];stack.pop_back();double lo=0,hi=1e300;if(!rayBox(p,d,n.box,lo,hi))continue;
            if(n.left){stack.push_back(n.left);stack.push_back(n.right);}else for(uint32_t i=n.begin;i<n.end;i++){double t;bool edge=false;if(rayTriangle(p,d,triangles[order[i]],t,edge)){count++;ambiguous|=edge;}}}if(!ambiguous)return (count&1)!=0;}
        throw std::runtime_error("ambiguous mesh sign; fail closed");}
};
// Numerical surface envelope, not a geometric dilation or a percentage of grid spacing.
// Node construction (lo + i*h), coordinate subtraction and closest-point reconstruction
// each round in binary64. 32 ulps of the input-coordinate/span scale allow these chained
// operations to leave a residual at an exactly incident point. This is an engineering
// roundoff envelope, not a conditioning proof for arbitrary degenerate triangles.
inline double surfaceRoundoffTolerance(const Mesh& mesh,V p){
    double coordinate=std::max({std::abs(p.x),std::abs(p.y),std::abs(p.z),std::abs(mesh.bounds.lo.x),std::abs(mesh.bounds.lo.y),std::abs(mesh.bounds.lo.z),std::abs(mesh.bounds.hi.x),std::abs(mesh.bounds.hi.y),std::abs(mesh.bounds.hi.z)});
    V span=mesh.bounds.hi-mesh.bounds.lo;double scale=std::max({coordinate,span.x,span.y,span.z});
    return 32*std::numeric_limits<double>::epsilon()*scale;
}
struct Field {
    uint32_t n;double h;V lo;std::vector<uint16_t> sdf,bdf;uint64_t corrected=0,missing=0;double maxHalfError=0;
    size_t index(uint32_t x,uint32_t y,uint32_t z) const{return x+size_t(n)*(y+size_t(n)*z);}
    V point(uint32_t x,uint32_t y,uint32_t z)const{return lo+V{double(x),double(y),double(z)}*h;}
    Field(const Mesh&mesh,uint32_t resolution=128):n(resolution){
        if(n<16||n>256)throw std::runtime_error("globalResolution must be 16..256");V extent=mesh.bounds.hi-mesh.bounds.lo;h=std::max({extent.x,extent.y,extent.z})/(n-9);if(!(h>0)||!std::isfinite(h))throw std::runtime_error("invalid field extent");
        lo=mesh.bounds.lo-V{4*h,4*h,4*h};size_t count=size_t(n)*n*n;sdf.resize(count);bdf.resize(count);std::vector<float> values(count);std::vector<uint8_t> interior(count);
        std::vector<uint8_t> resolved(mesh.componentBounds.size());
        // Refuse poorly resolved far-origin coordinates rather than silently widening the zero set.
        // The cap is a rejection criterion only; it never supplies the surface tolerance.
        V far=lo+V{double(n-1),double(n-1),double(n-1)}*h;
        if(std::max(surfaceRoundoffTolerance(mesh,lo),surfaceRoundoffTolerance(mesh,far))>h*1e-8)
            throw std::runtime_error("global field coordinates too far from origin for reliable surface classification");
        for(uint32_t z=0;z<n;z++)for(uint32_t y=0;y<n;y++)for(uint32_t x=0;x<n;x++){size_t i=index(x,y,z);V p=point(x,y,z);double d=mesh.nearest(p,0,false);
            bool surface=d<=surfaceRoundoffTolerance(mesh,p);
            // Classify numerical surface before parity. Surface is +0 in BOTH fields and
            // triggers Algorithm 2, but never certifies a resolved interior component.
            bool in=!surface&&mesh.inside(p);interior[i]=in;if(surface)d=0;values[i]=float(in?-d:d);sdf[i]=half(values[i]);
            if(in&&d>h*1e-8)for(size_t c=0;c<mesh.componentBounds.size();c++){auto&box=mesh.componentBounds[c];if(p.x>=box.lo.x&&p.x<=box.hi.x&&p.y>=box.lo.y&&p.y<=box.hi.y&&p.z>=box.lo.z&&p.z<=box.hi.z)resolved[c]=1;}
            double b=surface?0:(in?-d:mesh.nearest(p,h,true));if(b>=1e149){missing++;b=d;}bdf[i]=half(float(b));maxHalfError=std::max(maxHalfError,std::abs(double(unhalf(bdf[i]))-b));}
        // Algorithm 2, symmetric-gradient band: 5^3 neighborhood (interpolation + central-difference).
        for(uint32_t z=0;z<n;z++)for(uint32_t y=0;y<n;y++)for(uint32_t x=0;x<n;x++){bool near=false;for(int dz=-2;dz<=2&&!near;dz++)for(int dy=-2;dy<=2&&!near;dy++)for(int dx=-2;dx<=2;dx++){int a=int(x)+dx,b=int(y)+dy,c=int(z)+dz;if(a>=0&&b>=0&&c>=0&&a<int(n)&&b<int(n)&&c<int(n)&&values[index(a,b,c)]<=0){near=true;break;}}
            if(near){size_t i=index(x,y,z);bdf[i]=sdf[i];corrected++;}}
        // No interior grid sample means unresolved sheets/thin solids: refuse instead of inventing thickness.
        if(std::any_of(resolved.begin(),resolved.end(),[](uint8_t v){return v==0;}))throw std::runtime_error("unresolved thin component: no interior grid sample");
    }
    double sample(V p,bool backface)const{V q=(p-lo)*(1/h);
        if(!std::isfinite(q.x)||!std::isfinite(q.y)||!std::isfinite(q.z)||q.x<0||q.y<0||q.z<0||q.x>n-1||q.y>n-1||q.z>n-1)return std::numeric_limits<double>::quiet_NaN();
        return sampleGrid(q,backface);}
    // Internal interpolation helper; callers must supply finite in-domain lattice coordinates.
    double sampleGrid(V q,bool backface)const{
        int x=std::min(int(n)-2,int(std::floor(q.x))),y=std::min(int(n)-2,int(std::floor(q.y))),z=std::min(int(n)-2,int(std::floor(q.z)));
        auto&v=backface?bdf:sdf;double sum=0;for(int k=0;k<2;k++)for(int j=0;j<2;j++)for(int i=0;i<2;i++)sum+=unhalf(v[index(x+i,y+j,z+k)])*(i?q.x-x:1-(q.x-x))*(j?q.y-y:1-(q.y-y))*(k?q.z-z:1-(q.z-z));return sum;}
};
// Result flags: 1 budget, 2 nonfinite, 4 interval escape on backward step,
// 8 robust backward sign bracket, 16 overshoot beyond finite interval (unresolved).
struct Result {double t=0;uint32_t visits=0,hit=0,flags=0;};
// visits counts main-loop iterations ONLY, not initial/endpoint/bisection samples (GPU result.y same).
// observer sees every actual field evaluation, including initial, endpoint and bisection.
inline Result traceReference(const Field&f,V o,V d,double tmin,double tmax,bool bdf,uint32_t budget=512,bool strict=false,const std::function<void(double,double)>& observer={}){
    auto sample=[&](double t){double r=f.sample(o+d*t,bdf);if(observer)observer(t,r);return r;};
    Result out;if(!std::isfinite(o.x)||!std::isfinite(o.y)||!std::isfinite(o.z)||!std::isfinite(d.x)||!std::isfinite(d.y)||!std::isfinite(d.z)||!std::isfinite(tmin)||!std::isfinite(tmax)||tmin<0||tmax<tmin||std::abs(length(d)-1)>1e-4){out.flags=2;return out;}
    Box box;box.lo=f.lo;box.hi=f.lo+V{double(f.n-1),double(f.n-1),double(f.n-1)}*f.h;
    double low=tmin,high=tmax;if(!rayBox(o,d,box,low,high))return out;
    double t=low+f.h*1e-6,previousT=t,previousR=0,epsilon=f.h*.01;
    if(t>high){out.flags=16;return out;}
    bool initialInside=sample(t)<0;
    for(uint32_t i=0;i<budget;i++){double r=sample(t);out.visits++;if(!std::isfinite(r)){out.flags=2;return out;}
        if(std::abs(r)<epsilon){out.t=t;out.hit=1;return out;}
        if(i&&previousR<0&&r>0&&!initialInside){double a=t,b=previousT;for(int k=0;k<24;k++){double mid=(a+b)*.5,s=sample(mid);if(s>0)a=mid;else b=mid;}out.t=(a+b)*.5;out.hit=1;out.flags=8;return out;}
        if(initialInside&&i&&previousR<0&&r>0){double a=previousT,b=t;for(int k=0;k<24;k++){double mid=(a+b)*.5;if(sample(mid)<0)a=mid;else b=mid;}out.t=(a+b)*.5;out.hit=1;out.flags=8;return out;}
        double next=t+(initialInside?std::abs(r):r);previousT=t;previousR=r;
        if(next<low){out.flags=4;return out;}
        if(next>high){ // BDF is NOT an empty-space radius: inspect the interval endpoint before declaring a miss.
            double end=high-f.h*1e-6;if(end<=t){out.flags=16;return out;}double rEnd=sample(end);
            if(!std::isfinite(rEnd)){out.flags=2;return out;}if(rEnd<0&&r>0){double a=t,b=end;for(int k=0;k<24;k++){double mid=(a+b)*.5;if(sample(mid)>0)a=mid;else b=mid;}out.t=(a+b)*.5;out.hit=1;return out;}
            if(initialInside&&r<0&&rEnd>0){double a=t,b=end;for(int k=0;k<24;k++){double mid=(a+b)*.5;if(sample(mid)<0)a=mid;else b=mid;}out.t=(a+b)*.5;out.hit=1;return out;}
            out.flags=(strict||high==tmax)?16u:0u;return out;}
        if(next==t){out.flags=2;return out;}t=next;
    }out.flags=1;return out;
}
inline Result traceInterval(const Field& f,V o,V d,double tmin,double tmax,bool bdf,uint32_t budget=512,bool strict=false,const std::function<void(double,double)>& observer={}) {
    Result out;
    if(!std::isfinite(o.x)||!std::isfinite(o.y)||!std::isfinite(o.z)||!std::isfinite(d.x)||!std::isfinite(d.y)||!std::isfinite(d.z)||!std::isfinite(tmin)||!std::isfinite(tmax)||tmin<0||tmax<tmin||std::abs(length(d)-1)>1e-4){out.flags=2;return out;}
    Box box;box.lo=f.lo;box.hi=f.lo+V{double(f.n-1),double(f.n-1),double(f.n-1)}*f.h;
    double enter=-std::numeric_limits<double>::infinity(),exit=std::numeric_limits<double>::infinity();
    if(!rayBox(o,d,box,enter,exit))return out;
    double low=std::max(tmin,enter),high=std::min(tmax,exit);if(low>high)return out;
    bool userLimited=tmax<=exit;
    auto sample=[&](double t){
        // Only valid clipped t values reach this trace-local address correction.
        V q=(o+d*t-f.lo)*(1/f.h);
        q={std::clamp(q.x,0.,double(f.n-1)),std::clamp(q.y,0.,double(f.n-1)),std::clamp(q.z,0.,double(f.n-1))};
        double r=f.sampleGrid(q,bdf);if(observer)observer(t,r);return r;
    };
    double eps=f.h*.01;
    auto hit=[&](double t,uint32_t flags=0u){out.t=t;out.hit=1;out.flags=flags;return out;};
    auto bracket=[&](double a,double b,double ra,uint32_t flags){
        for(int k=0;k<24;k++){
            double m=a+(b-a)*.5;if(m==a||m==b)break;
            double rm=sample(m);if(!std::isfinite(rm)){out.flags=2;return out;}
            if((rm<0)==(ra<0)){a=m;ra=rm;}else b=m;
        }
        return hit(a+(b-a)*.5,flags);
    };
    double t=low,r=sample(t);
    if(!std::isfinite(r)){out.flags=2;return out;}
    if(std::abs(r)<eps)return hit(t);
    // A singleton is a single field-predicate query, not a mesh visibility proof.
    if(low==high)return out;
    bool initialInside=r<0;double previousT=t,previousR=0;
    for(uint32_t i=0;i<budget;i++){
        out.visits++;
        if(i){r=sample(t);if(!std::isfinite(r)){out.flags=2;return out;}if(std::abs(r)<eps)return hit(t);}
        if(i&&previousR<0&&r>0)return bracket(previousT,t,previousR,8);
        double next=t+(initialInside?std::abs(r):r);
        if(!std::isfinite(next)){out.flags=2;return out;}
        if(next<low||next>high){
            bool forward=next>high;double end=forward?high:low;
            double re=end==t?r:sample(end);
            if(!std::isfinite(re)){out.flags=2;return out;}
            if(std::abs(re)<eps)return hit(end);
            if((r<0)!=(re<0))return bracket(t,end,r,0);
            out.flags=forward?((strict||userLimited)?16u:0u):4u;return out;
        }
        if(next==t){out.flags=2;return out;}
        previousT=t;previousR=r;t=next;
    }
    out.flags=1;return out;
}

inline Result trace(const Field& f,V o,V d,double tmin,double tmax,bool bdf,uint32_t budget=512,bool strict=false,const std::function<void(double,double)>& observer={},bool intervalFix=false){
    return intervalFix?traceInterval(f,o,d,tmin,tmax,bdf,budget,strict,observer):traceReference(f,o,d,tmin,tmax,bdf,budget,strict,observer);
}
} // namespace GlobalBDF
