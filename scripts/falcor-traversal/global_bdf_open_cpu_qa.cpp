// SPDX-License-Identifier: MIT
// CPU-only correctness prototype. Explicit closed BDF + explicit SAT-cell UDF,
// TWO independent queries, then nearest candidate. Not a single BDF marcher,
// not a GPU/JFA/R8 reproduction, and not a performance experiment.
#include "../../Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h"
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <string>
using namespace GlobalBDF;
namespace OpenCPU {
struct Grid {
    V lo{-1.5,-1.5,-1.5}; double h=.125; int n=25;
    std::vector<Box> cells;
    std::vector<uint32_t> keys;
    // CPU transcription of OUR Build.cs.slang separated()/overlaps(), lines 25..42.
    // Double arithmetic here is deliberately not advertised as GPU float equivalence.
    static bool separated(V axis,V a,V b,V c) {
        double aa=dot(axis,a),bb=dot(axis,b),cc=dot(axis,c);
        double r=.50001*(std::abs(axis.x)+std::abs(axis.y)+std::abs(axis.z));
        return std::min({aa,bb,cc})>r || std::max({aa,bb,cc}) < -r;
    }
    static bool overlaps(V center,V va,V vb,V vc) {
        V a=va-center,b=vb-center,c=vc-center,mn=vmin(a,vmin(b,c)),mx=vmax(a,vmax(b,c));
        for(int k=0;k<3;k++)if(mn[k]>.50001||mx[k]<-.50001)return false;
        V edges[]={b-a,c-b,a-c};
        if(separated(cross(edges[0],edges[1]),a,b,c))return false;
        for(V e:edges)if(separated({0,-e.z,e.y},a,b,c)||separated({e.z,0,-e.x},a,b,c)||separated({-e.y,e.x,0},a,b,c))return false;
        return true;
    }
    explicit Grid(const std::vector<Triangle>& sheets) {
        if(sheets.empty())throw std::runtime_error("explicit sheet set must be nonempty");
        for(const auto&t:sheets){
            for(V p:{t.a,t.b,t.c})for(int k=0;k<3;k++)if(!std::isfinite(p[k]))throw std::runtime_error("nonfinite sheet");
            V e=cross((t.b-t.a)*(1/h),(t.c-t.a)*(1/h));
            if(std::max({std::abs(e.x),std::abs(e.y),std::abs(e.z)})<1e-12)throw std::runtime_error("degenerate sheet");
            for(V p:{t.a,t.b,t.c})for(int k=0;k<3;k++)if(p[k]<lo[k]||p[k]>lo[k]+(n-1)*h)throw std::runtime_error("sheet outside prototype grid");
        }
        for(int z=0;z<n;z++)for(int y=0;y<n;y++)for(int x=0;x<n;x++) {
            V center{double(x),double(y),double(z)};bool occupied=false;
            for(const auto&t:sheets) {
                V a=(t.a-lo)*(1/h),b=(t.b-lo)*(1/h),c=(t.c-lo)*(1/h);
                V mn=vmin(a,vmin(b,c)),mx=vmax(a,vmax(b,c));bool candidate=true;
                // Shader bounds constrain only the two non-dominant axes.
                // The dominant interval is recomputed from the plane, including
                // .50001 expansion (Build.cs.slang lines 63..80).
                V normal=cross(b-a,c-a);double nx=std::abs(normal.x),ny=std::abs(normal.y),nz=std::abs(normal.z);
                int dominant=nx>=ny&&nx>=nz?0:(ny>=nz?1:2),u=dominant==0?1:0,v=dominant==2?1:2;
                for(int k:{u,v})if(center[k]<std::ceil(mn[k]-.5)||center[k]>std::floor(mx[k]+.5))candidate=false;
                double depth=a[dominant]-(normal[u]*(center[u]-a[u])+normal[v]*(center[v]-a[v]))/normal[dominant];
                double radius=.5*(std::abs(normal[u])+std::abs(normal[v]))/std::abs(normal[dominant]);
                if(center[dominant]<std::ceil(depth-radius-.50001)||center[dominant]>std::floor(depth+radius+.50001))candidate=false;
                if(candidate&&overlaps(center,a,b,c)){occupied=true;break;}
            }
            if(occupied){V p=lo+center*h;Box b;b.lo=p-V{h*.5,h*.5,h*.5};b.hi=p+V{h*.5,h*.5,h*.5};cells.push_back(b);keys.push_back(uint32_t(x+n*(y+n*z)));}
        }
        if(cells.empty())throw std::runtime_error("no SAT cells");
    }
    double distance(V p)const {
        // Exact Euclidean distance to the union of CLOSED occupied cell boxes.
        // Not the original SDF's approximate nearest-seed-center distance.
        double best=1e300;
        for(const auto&b:cells){V c=(b.lo+b.hi)*.5,r=(b.hi-b.lo)*.5,q=p-c;
            double sum=0;for(int k=0;k<3;k++){double a=std::max(std::abs(q[k])-r[k],0.);sum+=a*a;}best=std::min(best,sum);}
        return std::sqrt(best);
    }
};
// Independent triangle-driven enumeration of shader dispatch candidate loops.
// Shares only the SAT predicate: this checks candidate enumeration, not SAT itself.
std::vector<uint32_t> shaderLoopKeys(const Grid&g,const std::vector<Triangle>&tris){
    std::vector<uint32_t> keys;
    for(const auto&t:tris){V a=(t.a-g.lo)*(1/g.h),b=(t.b-g.lo)*(1/g.h),c=(t.c-g.lo)*(1/g.h),nn=cross(b-a,c-a);
        double ab[]={std::abs(nn.x),std::abs(nn.y),std::abs(nn.z)};int dom=ab[0]>=ab[1]&&ab[0]>=ab[2]?0:(ab[1]>=ab[2]?1:2);
        int u=dom==0?1:0,v=dom==2?1:2;V mn=vmin(a,vmin(b,c)),mx=vmax(a,vmax(b,c));
        for(int yy=std::max(0,int(std::ceil(mn[v]-.5)));yy<=std::min(g.n-1,int(std::floor(mx[v]+.5)));yy++)
        for(int xx=std::max(0,int(std::ceil(mn[u]-.5)));xx<=std::min(g.n-1,int(std::floor(mx[u]+.5)));xx++){
            double z=a[dom]-(nn[u]*(xx-a[u])+nn[v]*(yy-a[v]))/nn[dom],rad=.5*(ab[u]+ab[v])/ab[dom];
            for(int zz=std::max(0,int(std::ceil(z-rad-.50001)));zz<=std::min(g.n-1,int(std::floor(z+rad+.50001)));zz++){
                double p[3]={};p[u]=xx;p[v]=yy;p[dom]=zz;
                if(Grid::overlaps({p[0],p[1],p[2]},a,b,c))keys.push_back(uint32_t(p[0]+g.n*(p[1]+g.n*p[2])));
            }
        }
    }
    std::sort(keys.begin(),keys.end());keys.erase(std::unique(keys.begin(),keys.end()),keys.end());return keys;
}
struct Ray {std::string name;V o,d;double low=0,high=5;};
// Independent GT implementation: long-double slabs, no GlobalBDF::rayBox call.
// Closed-cell occupancy at low means a t=low hit (not forward-exit).
double cellTruth(const Grid&g,const Ray&r) {
    long double best=1e100L;
    for(const auto&b:g.cells){long double begin=r.low,end=r.high;bool valid=true;
        for(int k=0;k<3;k++){
            long double o=r.o[k],d=r.d[k];
            if(d==0){if(o<b.lo[k]||o>b.hi[k])valid=false;}
            else{long double t0=((long double)b.lo[k]-o)/d,t1=((long double)b.hi[k]-o)/d;if(t0>t1)std::swap(t0,t1);begin=std::max(begin,t0);end=std::min(end,t1);}
        }
        if(valid&&begin<=end)best=std::min(best,begin);
    }
    return best==1e100L?-1:double(best);
}
// Independent triangle GT: plane intersection + oriented edge predicates in long
// double, not the production Moller-Trumbore. Coplanar rays have no isolated
// triangle crossing; cell GT still includes their tangency/occupancy.
struct L {long double x,y,z;};
L sub(L a,L b){return {a.x-b.x,a.y-b.y,a.z-b.z};}
L cp(L a,L b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
long double dp(L a,L b){return a.x*b.x+a.y*b.y+a.z*b.z;}
L ld(V a){return {a.x,a.y,a.z};}
double triangleTruth(const std::vector<Triangle>&tris,const Ray&r) {
    long double best=1e100L;
    for(const auto&t:tris){L a=ld(t.a),b=ld(t.b),c=ld(t.c),o=ld(r.o),d=ld(r.d),n=cp(sub(b,a),sub(c,a));long double den=dp(n,d);
        if(den==0)continue;
        long double s=dp(n,sub(a,o))/den;if(s<r.low||s>r.high)continue;
        L p={o.x+s*d.x,o.y+s*d.y,o.z+s*d.z};
        if(dp(cp(sub(b,a),sub(p,a)),n)<0||dp(cp(sub(c,b),sub(p,b)),n)<0||dp(cp(sub(a,c),sub(p,c)),n)<0)continue;
        best=std::min(best,s);
    }
    return best==1e100L?-1:double(best);
}
Result sheetTrace(const Grid&g,const Ray&r,uint32_t budget=4096) {
    Result out;double t=r.low;const double epsilon=g.h*1e-8;
    for(int k=0;k<3;k++)if(!std::isfinite(r.o[k])||!std::isfinite(r.d[k])){out.flags=2;return out;}
    if(r.high<r.low||r.low<0||!std::isfinite(r.low)||!std::isfinite(r.high)||!std::isfinite(length(r.d))||std::abs(length(r.d)-1)>1e-12){out.flags=2;return out;}
    for(uint32_t i=0;i<budget;i++){
        double v=g.distance(r.o+r.d*t);out.visits++;
        if(!std::isfinite(v)){out.flags=2;return out;}
        if(v<=epsilon){out.hit=1;out.t=t;return out;}
        // Here and ONLY here UDF is an empty-space radius. A distance larger
        // than the remaining finite segment certifies no cell hit in it.
        if(v>r.high-t)return out;
        double next=t+v;if(next<=t){out.flags=2;return out;}t=next;
    }
    out.flags=1;return out; // asymptotic/budget is unresolved, never certified miss
}
void box(std::vector<Triangle>&t,V l,V h){V p[8];for(int i=0;i<8;i++)p[i]={i&1?h.x:l.x,i&2?h.y:l.y,i&4?h.z:l.z};int fs[12][3]={{0,2,3},{0,3,1},{4,5,7},{4,7,6},{0,1,5},{0,5,4},{2,6,7},{2,7,3},{0,4,6},{0,6,2},{1,3,7},{1,7,5}};for(auto&f:fs)t.push_back({p[f[0]],p[f[1]],p[f[2]],{}});}
struct Stats {unsigned fn=0,fp=0,unresolved=0,hits=0,misses=0;double maxDepth=0;
    void add(Result r,double truth){if(r.flags&&!r.hit){unresolved++;return;}if(r.hit){hits++;if(truth<0)fp++;else maxDepth=std::max(maxDepth,std::abs(r.t-truth));}else {misses++;if(truth>=0)fn++;}}
    void emit(std::ostream&o)const{o<<"{\"FN\":"<<fn<<",\"FP\":"<<fp<<",\"unresolved\":"<<unresolved<<",\"hits\":"<<hits<<",\"misses\":"<<misses<<",\"maxDepthError\":"<<maxDepth<<"}";}
};
double nearest(double a,double b){return a<0?b:b<0?a:std::min(a,b);}
}
int main(int argc,char**argv)try {
    using namespace OpenCPU;
    if(argc!=3)throw std::runtime_error("usage: executable summary.json rays.jsonl");
    std::ofstream summary(argv[1]),records(argv[2]);if(!summary||!records)throw std::runtime_error("cannot open output");
    summary<<std::setprecision(17);records<<std::setprecision(17);
    summary<<"{\"prototype\":\"explicit-closed-BDF-plus-SAT-cell-UDF-two-queries\",\"gridCell\":0.125,\"sheetEpsilon\":1.25e-9,\"closedResolution\":32,\"closedStrict\":true,\"intervalFix\":true,\"triangleCoplanar\":\"no isolated crossing\",\"cases\":[";
    unsigned hardFailures=0,occupancyChecks=0,invalidChecks=0,epsilonFPChecks=0;std::vector<uint32_t> originalKeys;bool comma=false;
    // Offset regressions include reviewer's z=.0625005 counterexample, both
    // half-cell sides, winding reversal, and slanted sheets. No GPU claim.
    for(double offset:{-.0625005,-.0625,-.0624995,.0624995,.0625,.0625005})for(bool tilted:{false,true}){
        std::vector<Triangle> s={{{-.8,-.7,offset},{.9,-.7,offset+(tilted?.21:0)},{-.8,.9,offset+(tilted?.09:0)},{}}};
        Grid g(s);auto expected=shaderLoopKeys(g,s);if(g.keys!=expected)hardFailures++;occupancyChecks++;
        std::swap(s[0].b,s[0].c);Grid flipped(s);if(flipped.keys!=g.keys||flipped.keys!=shaderLoopKeys(flipped,s))hardFailures++;occupancyChecks++;
        if(offset==.0625005&&!tilted){bool lower=false,upper=false;for(auto key:g.keys){lower|=key/(25*25)==12;upper|=key/(25*25)==13;}if(!lower||!upper)hardFailures++;}
    }
    for(std::string name:{"single","flipped","crossed","closed-plus-sheet"}) {
        std::vector<Triangle>sheets={{{-.8,-.7,0},{.9,-.7,0},{-.8,.9,0},{}}},closed;
        if(name=="flipped")std::swap(sheets[0].b,sheets[0].c);
        if(name=="crossed")sheets.push_back({{0,-.7,-.8},{0,.9,-.8},{0,-.7,.9},{}});
        if(name=="closed-plus-sheet")box(closed,{-.65,-.65,.4},{.65,.65,1.1});
        Grid grid(sheets);if(grid.keys!=shaderLoopKeys(grid,sheets))hardFailures++;
        if(name=="single"){
            for(double bad:{std::numeric_limits<double>::quiet_NaN(),std::numeric_limits<double>::infinity(),-std::numeric_limits<double>::infinity()})for(int k=0;k<3;k++)for(bool origin:{false,true}){
                Ray r{"invalid",{0,0,-1},{0,0,1}};double a[3]={r.o.x,r.o.y,r.o.z},b[3]={r.d.x,r.d.y,r.d.z};if(origin)a[k]=bad;else b[k]=bad;r.o={a[0],a[1],a[2]};r.d={b[0],b[1],b[2]};auto q=sheetTrace(grid,r);if(q.hit||q.flags!=2)hardFailures++;invalidChecks++;
            }
            for(Ray r:std::vector<Ray>{{"bad-norm",{0,0,-1},{0,0,2}}, {"bad-interval",{0,0,-1},{0,0,1},1,0},{"nan-low",{0,0,-1},{0,0,1},std::numeric_limits<double>::quiet_NaN(),1},{"inf-high",{0,0,-1},{0,0,1},0,std::numeric_limits<double>::infinity()}}){auto q=sheetTrace(grid,r);if(q.hit||q.flags!=2)hardFailures++;invalidChecks++;}
            // The existing epsilon is a near-cell predicate, NOT exact set
            // membership. Preserve and explicitly expose its singleton FP.
            Ray near{"epsilon-near-outside",{-.5,-.5,.062500000625},{0,0,1},0,0};auto q=sheetTrace(grid,near);double gt=cellTruth(grid,near);
            if(!q.hit||q.t!=0||gt>=0)hardFailures++;else epsilonFPChecks++;
            records<<"{\"regression\":\"epsilon-singleton-near-outside\",\"originZ\":0.062500000625,\"low\":0,\"high\":0,\"hit\":"<<q.hit<<",\"cellGT\":"<<gt<<",\"interpretation\":\"expected tolerance FP; not exact occupancy\"}\n";
        }
        if(name=="single")originalKeys=grid.keys;
        bool flipEqual=name!="flipped"||originalKeys==grid.keys;if(!flipEqual)hardFailures++;
        std::unique_ptr<Mesh>mesh;std::unique_ptr<Field>field;if(!closed.empty()){mesh=std::make_unique<Mesh>(closed);field=std::make_unique<Field>(*mesh,32);}
        std::vector<Triangle>all=closed;all.insert(all.end(),sheets.begin(),sheets.end());
        std::vector<Ray>rays;
        for(double x:{-.85,-.5,0.,.5,.95})for(double y:{-.75,-.5,0.,.5,.95})for(int side:{-1,1})rays.push_back({"two-sided",{x,y,side*1.4},{0,0,double(-side)}});
        rays.push_back({"origin-in-cell",{-.5,-.5,0},{0,0,1}});
        rays.push_back({"origin-on-cell-boundary",{-.5,-.5,.0625},{0,0,1}});
        rays.push_back({"cell-face-tangent",{-1.4,-.5,.0625},{1,0,0}});
        rays.push_back({"cell-edge-tangent",{-1.4,-.6875,.0625},{1,0,0}});
        rays.push_back({"cell-grazing-outside",{-1.4,-.5,.0625001},{1,0,0}});
        rays.push_back({"triangle-coplanar",{-1.4,-.5,0},{1,0,0}});
        rays.push_back({"finite-before-cell",{-.5,-.5,-1},{0,0,1},0,.9});
        rays.push_back({"finite-in-cell-before-triangle",{-.5,-.5,-1},{0,0,1},0,.95});
        rays.push_back({"finite-exact-cell",{-.5,-.5,-1},{0,0,1},0,.9375});
        rays.push_back({"singleton-cell",{-.5,-.5,-1},{0,0,1},.9375,.9375});
        rays.push_back({"singleton-clear",{-.5,-.5,-1},{0,0,1},.8,.8});
        rays.push_back({"closed-first",{0,0,1.4},{0,0,-1}});
        rays.push_back({"closed-inside",{0,0,.7},{0,0,1}});
        rays.push_back({"oblique",{-1.2,-.5,-1.2},{.6,0,.8}});
        Stats sheetCell,sheetTri,hybridModel,hybridTri;unsigned closedUnresolved=0,bdfDifferent=0,fpCoplanar=0,fpThickness=0;double bdfMaxExcess=0;
        if(field)for(size_t i=0;i<field->sdf.size();i++){double a=unhalf(field->bdf[i]),b=unhalf(field->sdf[i]);if(a>b+1e-6)bdfDifferent++;bdfMaxExcess=std::max(bdfMaxExcess,a-b);}
        for(const auto&r:rays){Result s=sheetTrace(grid,r),c;if(field)c=trace(*field,r.o,r.d,r.low,r.high,true,512,true,{},true);
            double st=cellTruth(grid,r),tt=triangleTruth(sheets,r),ct=triangleTruth(closed,r);
            if(r.name=="origin-in-cell"||r.name=="origin-on-cell-boundary")if(!s.hit||s.t!=r.low||st!=r.low)hardFailures++;
            if(r.name=="finite-before-cell"||r.name=="singleton-clear")if(s.hit||s.flags||st>=0)hardFailures++;
            if(r.name=="finite-exact-cell"||r.name=="singleton-cell")if(!s.hit||std::abs(s.t-.9375)>1e-12||st!=.9375)hardFailures++;
            Result h=s;if(c.hit&&(!h.hit||c.t<h.t))h=c;
            // A candidate is not a proven closest hit if the other query is unresolved.
            bool unresolved=(c.flags&&!c.hit)||(s.flags&&!s.hit);
            if(unresolved){closedUnresolved+=(c.flags&&!c.hit);h.flags|=16;}
            sheetCell.add(s,st);sheetTri.add(s,tt);
            if(s.hit&&tt<0){bool coplanar=false;
                for(const auto&t:sheets){L a=ld(t.a),n=cp(sub(ld(t.b),a),sub(ld(t.c),a));if(dp(n,ld(r.d))==0&&dp(n,sub(ld(r.o),a))==0)coplanar=true;}
                // Coplanar category takes precedence: zero-thickness GT has no
                // isolated crossing. Remaining FP is occupied-cell thickening.
                if(coplanar)fpCoplanar++;else fpThickness++;
            }
            if(unresolved){hybridModel.unresolved++;hybridTri.unresolved++;}
            else{hybridModel.add(h,nearest(st,ct));hybridTri.add(h,triangleTruth(all,r));}
            records<<"{\"case\":\""<<name<<"\",\"ray\":\""<<r.name<<"\",\"o\":["<<r.o.x<<","<<r.o.y<<","<<r.o.z<<"],\"d\":["<<r.d.x<<","<<r.d.y<<","<<r.d.z<<"],\"low\":"<<r.low<<",\"high\":"<<r.high<<",\"sheetResult\":["<<s.hit<<","<<s.t<<","<<s.flags<<"],\"closedResult\":["<<c.hit<<","<<c.t<<","<<c.flags<<"],\"hybridResult\":["<<h.hit<<","<<h.t<<","<<h.flags<<"],\"sheetCellGT\":"<<st<<",\"sheetTriangleGT\":"<<tt<<",\"closedTriangleGT\":"<<ct<<",\"hybridModelGT\":"<<nearest(st,ct)<<",\"hybridTriangleGT\":"<<triangleTruth(all,r)<<"}\n";
        }
        Result budget=sheetTrace(grid,{{},{-.5,-.5,-1},{0,0,1},0,5},0);if(budget.hit||budget.flags!=1)hardFailures++;
        if(sheetCell.fn||sheetCell.fp||sheetCell.maxDepth>1e-7)hardFailures++;
        // r2 explicit model gate: zero decided FN/FP and depth <=1e-4.
        // This local engineering bound is not the original triangle quality
        // gate and does not waive triangle FP or unresolved rays.
        if(hybridModel.fn||hybridModel.fp||hybridModel.maxDepth>1e-4)hardFailures++;
        if(field&&bdfDifferent==0)hardFailures++;
        if(comma)summary<<",";comma=true;
        summary<<"{\"name\":\""<<name<<"\",\"SATCells\":"<<grid.cells.size()<<",\"rays\":"<<rays.size()<<",\"flipOccupancyEqual\":"<<(flipEqual?"true":"false")<<",\"sheetVsCell\":";sheetCell.emit(summary);
        summary<<",\"sheetVsTriangle\":";sheetTri.emit(summary);summary<<",\"sheetTriangleFPCoplanarDefinition\":"<<fpCoplanar<<",\"sheetTriangleFPCellThickness\":"<<fpThickness;summary<<",\"hybridVsModel\":";hybridModel.emit(summary);summary<<",\"hybridVsTriangle\":";hybridTri.emit(summary);
        summary<<",\"closedUnresolved\":"<<closedUnresolved<<",\"closedBDFNodesAboveSDF\":"<<bdfDifferent<<",\"closedMaxBDFExcess\":"<<bdfMaxExcess<<"}";
    }
    summary<<"],\"candidateLoopRegressionChecks\":"<<occupancyChecks<<",\"invalidInputChecks\":"<<invalidChecks<<",\"epsilonSingletonExpectedFP\":"<<epsilonFPChecks<<",\"epsilonMeaning\":\"near-cell predicate; not exact occupancy\",\"hybridModelDepthGate\":0.0001,\"hardFailures\":"<<hardFailures<<"}\n";
    std::cout<<"CPU open prototype finished; hardFailures="<<hardFailures<<". Triangle differences and closed unresolved remain evidence, not waived quality gates.\n";
    return hardFailures?1:0;
}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 2;}
