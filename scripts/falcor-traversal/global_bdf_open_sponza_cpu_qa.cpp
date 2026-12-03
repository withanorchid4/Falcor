// SPDX-License-Identifier: MIT
// Complete-scene CPU INPUT/QUERY CONTROL, NOT a BDF test. No production wiring.
// Reuse r2 SAT predicate and independent long-double triangle predicates unchanged.
#define main open_toy_main
#include "global_bdf_open_cpu_qa.cpp"
#undef main
#include <chrono>
#include <filesystem>
#include <sstream>
#define NOMINMAX
#include <windows.h>
#include <psapi.h>
#undef near
#undef far
#include "global_bdf_open_sponza_fixed_field.h"
namespace SponzaControl {
using namespace GlobalBDF;
using OpenCPU::Ray;
struct Tree {
    struct Node {Box box;uint32_t begin,end,left=0,right=0;};
    std::vector<Box> boxes;std::vector<uint32_t> order;std::vector<Node> nodes;
    explicit Tree(std::vector<Box> b):boxes(std::move(b)){if(boxes.empty())throw std::runtime_error("empty BVH");order.resize(boxes.size());std::iota(order.begin(),order.end(),0);build(0,uint32_t(order.size()));}
    uint32_t build(uint32_t a,uint32_t b){uint32_t id=uint32_t(nodes.size());nodes.push_back({});Box box,centers;
        for(uint32_t i=a;i<b;i++){auto&q=boxes[order[i]];box.add(q.lo);box.add(q.hi);centers.add((q.lo+q.hi)*.5);}nodes[id]={box,a,b};
        if(b-a>8){V e=centers.hi-centers.lo;int axis=e.y>e.x?1:0;if(e.z>e[axis])axis=2;uint32_t m=a+(b-a)/2;
            std::nth_element(order.begin()+a,order.begin()+m,order.begin()+b,[&](uint32_t i,uint32_t j){return boxes[i].lo[axis]+boxes[i].hi[axis]<boxes[j].lo[axis]+boxes[j].hi[axis];});
            uint32_t l=build(a,m),r=build(m,b);nodes[id].left=l;nodes[id].right=r;}return id;}
    double distance(V p,uint64_t& tests)const {double best=1e300;std::vector<uint32_t> stack{0};
        while(!stack.empty()){auto&n=nodes[stack.back()];stack.pop_back();if(distance2(p,n.box)>best)continue;
            if(n.left){double a=distance2(p,nodes[n.left].box),b=distance2(p,nodes[n.right].box);if(a<b){stack.push_back(n.right);stack.push_back(n.left);}else{stack.push_back(n.left);stack.push_back(n.right);}}
            else for(uint32_t i=n.begin;i<n.end;i++){tests++;best=std::min(best,distance2(p,boxes[order[i]]));}}
        return std::sqrt(best);}
    // Independent GT slabs: exact zero direction, long double, inclusive ends.
    static bool slab(const Box&b,const Ray&r,long double&low,long double&high){
        for(int k=0;k<3;k++){long double o=r.o[k],d=r.d[k];if(d==0){if(o<b.lo[k]||o>b.hi[k])return false;}
            else {long double a=((long double)b.lo[k]-o)/d,c=((long double)b.hi[k]-o)/d;if(a>c)std::swap(a,c);low=std::max(low,a);high=std::min(high,c);if(low>high)return false;}}return true;}
    double truth(const Ray&r,const std::vector<Triangle>*tris,uint64_t&tests)const{
        using namespace OpenCPU;long double best=r.high;bool found=false;std::vector<uint32_t>stack{0};
        while(!stack.empty()){auto&n=nodes[stack.back()];stack.pop_back();long double a=r.low,b=best;if(!slab(n.box,r,a,b))continue;
            if(n.left){stack.push_back(n.left);stack.push_back(n.right);}else for(uint32_t i=n.begin;i<n.end;i++){uint32_t j=order[i];tests++;
                long double t=r.low,end=best;if(!slab(boxes[j],r,t,end))continue;
                if(tris){const auto&q=(*tris)[j];L aa=ld(q.a),bb=ld(q.b),cc=ld(q.c),o=ld(r.o),d=ld(r.d),nn=cp(sub(bb,aa),sub(cc,aa));long double den=dp(nn,d);if(den==0)continue;
                    t=dp(nn,sub(aa,o))/den;if(t<r.low||t>best)continue;L p={o.x+t*d.x,o.y+t*d.y,o.z+t*d.z};
                    if(dp(cp(sub(bb,aa),sub(p,aa)),nn)<0||dp(cp(sub(cc,bb),sub(p,bb)),nn)<0||dp(cp(sub(aa,cc),sub(p,cc)),nn)<0)continue;}
                best=t;found=true;}}
        return found?double(best):-1;}
};
struct Grid {
    V lo;double h;int n;std::vector<uint32_t> keys;uint64_t candidates=0,degenerate=0;std::vector<Box> cells;
    Grid(const std::vector<Triangle>&tris,double spacing):h(spacing){Box bounds;for(auto&t:tris)for(V p:{t.a,t.b,t.c}){for(int k=0;k<3;k++)if(!std::isfinite(p[k]))throw std::runtime_error("nonfinite raw geometry");bounds.add(p);}
        lo={std::floor(bounds.lo.x/h)*h-h,std::floor(bounds.lo.y/h)*h-h,std::floor(bounds.lo.z/h)*h-h};V ext=bounds.hi-lo;n=int(std::ceil(std::max({ext.x,ext.y,ext.z})/h))+2;
        if(n<3||n>512)throw std::runtime_error("preflight grid n outside 3..512");size_t count=size_t(n)*n*n;std::vector<uint8_t>occupied(count);
        auto add=[&](int x,int y,int z,V a,V b,V c){candidates++;if(OpenCPU::Grid::overlaps({double(x),double(y),double(z)},a,b,c))occupied[x+size_t(n)*(y+size_t(n)*z)]=1;};
        for(auto&t:tris){V a=(t.a-lo)*(1/h),b=(t.b-lo)*(1/h),c=(t.c-lo)*(1/h),nn=cross(b-a,c-a),mn=vmin(a,vmin(b,c)),mx=vmax(a,vmax(b,c));double ab[]={std::abs(nn.x),std::abs(nn.y),std::abs(nn.z)};int dom=ab[0]>=ab[1]&&ab[0]>=ab[2]?0:(ab[1]>=ab[2]?1:2);
            if(ab[dom]==0){degenerate++; // Preserve zero-area triangles as their segment/point SAT limit; never drop them.
                for(int z=std::max(0,int(std::ceil(mn.z-.50001)));z<=std::min(n-1,int(std::floor(mx.z+.50001)));z++)for(int y=std::max(0,int(std::ceil(mn.y-.50001)));y<=std::min(n-1,int(std::floor(mx.y+.50001)));y++)for(int x=std::max(0,int(std::ceil(mn.x-.50001)));x<=std::min(n-1,int(std::floor(mx.x+.50001)));x++)add(x,y,z,a,b,c);continue;}
            int u=dom==0?1:0,v=dom==2?1:2;
            for(int yy=std::max(0,int(std::ceil(mn[v]-.5)));yy<=std::min(n-1,int(std::floor(mx[v]+.5)));yy++)for(int xx=std::max(0,int(std::ceil(mn[u]-.5)));xx<=std::min(n-1,int(std::floor(mx[u]+.5)));xx++){
                double depth=a[dom]-(nn[u]*(xx-a[u])+nn[v]*(yy-a[v]))/nn[dom],rad=.5*(ab[u]+ab[v])/ab[dom];
                for(int zz=std::max(0,int(std::ceil(depth-rad-.50001)));zz<=std::min(n-1,int(std::floor(depth+rad+.50001)));zz++){int p[3]={};p[u]=xx;p[v]=yy;p[dom]=zz;add(p[0],p[1],p[2],a,b,c);}}}
        for(size_t i=0;i<count;i++)if(occupied[i]){keys.push_back(uint32_t(i));V p=lo+V{double(i%n),double((i/n)%n),double(i/(size_t(n)*n))}*h;Box b;b.lo=p-V{h*.5,h*.5,h*.5};b.hi=p+V{h*.5,h*.5,h*.5};cells.push_back(b);}
    }
};
Result march(const Tree&cells,double h,const Ray&r,uint32_t budget,uint64_t&tests){Result out;double t=r.low;
    for(uint32_t i=0;i<budget;i++){double v=cells.distance(r.o+r.d*t,tests);out.visits++;if(!std::isfinite(v)){out.flags=2;return out;}if(v<=h*1e-8){out.hit=1;out.t=t;return out;}
        if(v>r.high-t)return out;double next=t+v;if(next<=t){out.flags=2;return out;}t=next;}out.flags=1;return out;}
void vec(std::ostream&o,V p){o<<"["<<p.x<<","<<p.y<<","<<p.z<<"]";}
}
int main(int argc,char**argv)try{
    using namespace SponzaControl;using Clock=std::chrono::steady_clock;auto start=Clock::now();
    if(argc!=4&&argc!=5&&argc!=6)throw std::runtime_error("usage: exe full-triangles-f64.bin output-directory cell-spacing [closed-ids-u32.bin]");std::filesystem::path out(argv[2]);if(!std::filesystem::is_directory(out))throw std::runtime_error("output directory must exist");
    double h=std::stod(argv[3]);if(!std::isfinite(h)||h<=0)throw std::runtime_error("invalid spacing");
    std::ifstream input(argv[1],std::ios::binary|std::ios::ate);auto bytes=input.tellg();if(bytes<=0||uint64_t(bytes)%72)throw std::runtime_error("invalid triangle raw");input.seekg(0);std::vector<Triangle>triangles(size_t(bytes)/72);
    for(auto&t:triangles){double a[9];input.read(reinterpret_cast<char*>(a),72);t.a={a[0],a[1],a[2]};t.b={a[3],a[4],a[5]};t.c={a[6],a[7],a[8]};}if(!input)throw std::runtime_error("short raw read");
    if(triangles.size()!=262267)throw std::runtime_error("expected complete 262267-triangle Sponza input");
    std::vector<Box>tb;for(auto&t:triangles){Box b;b.add(t.a);b.add(t.b);b.add(t.c);tb.push_back(b);}Tree mesh(std::move(tb));auto meshDone=Clock::now();
    std::vector<Triangle>closed,sheets;std::unique_ptr<Mesh> closedMesh;std::unique_ptr<Field> field;
    if(argc>=5){std::ifstream ids(argv[4],std::ios::binary|std::ios::ate);auto size=ids.tellg();if(size<=0||uint64_t(size)%4)throw std::runtime_error("bad closed IDs");ids.seekg(0);std::vector<uint8_t>mark(triangles.size());for(size_t i=0;i<size_t(size)/4;i++){uint32_t id;ids.read(reinterpret_cast<char*>(&id),4);if(id>=mark.size()||mark[id])throw std::runtime_error("bad duplicate closed ID");mark[id]=1;}for(size_t i=0;i<triangles.size();i++)(mark[i]?closed:sheets).push_back(triangles[i]);closedMesh=std::make_unique<Mesh>(closed);
        std::cout<<"closed mesh accepted triangles="<<closed.size()<<"; building fixed 128^3 field"<<std::endl;
        try{if(argc==6){std::ifstream old(argv[5],std::ios::binary|std::ios::ate);auto nb=old.tellg();if(nb<=0||uint64_t(nb)%4)throw std::runtime_error("invalid frozen original IDs");old.seekg(0);std::vector<Triangle>original;for(size_t i=0;i<size_t(nb)/4;i++){uint32_t id;old.read(reinterpret_cast<char*>(&id),4);if(id>=triangles.size())throw std::runtime_error("bad frozen ID");original.push_back(triangles[id]);}Mesh originalMesh(original);field=buildSponzaFixedField(*closedMesh,originalMesh);}else field=std::make_unique<Field>(*closedMesh,128);}catch(const std::exception&e){std::ofstream blocked(out/"mixed-build-blocked.json");blocked<<"{\"status\":\"BLOCKED_EXISTING_FIELD_CHECK\",\"closedTriangles\":"<<closed.size()<<",\"sheetTriangles\":"<<sheets.size()<<",\"resolution\":128,\"reason\":\""<<e.what()<<"\"}\n";throw;}
    }else sheets=triangles;
    Grid grid(sheets,h);Tree cells(grid.cells);auto gridDone=Clock::now();std::ofstream keyfile(out/"occupied-cell-keys-u32.bin",std::ios::binary);keyfile.write(reinterpret_cast<char*>(grid.keys.data()),grid.keys.size()*4);keyfile.close();
    std::vector<Ray>rays;double diagonal=length(mesh.nodes[0].box.hi-mesh.nodes[0].box.lo),offset=4*h;
    for(size_t i=0;i<512;i++){auto&t=triangles[(i*triangles.size())/512];V p=(t.a+t.b+t.c)*(1./3),n=cross(t.b-t.a,t.c-t.a);bool degenerateFixture=length(n)==0;if(degenerateFixture)n={0,1,0};n=n*(1/length(n));V tangent=t.b-t.a;if(length(tangent)==0)tangent={1,0,0};tangent=tangent*(1/length(tangent));
        for(int s:{-1,1}){rays.push_back({degenerateFixture?"degenerate-fixture-fallback-long":"surface-two-sided-long",p+n*(s*offset),n*double(-s),0,diagonal*2});rays.push_back({degenerateFixture?"degenerate-fixture-fallback-short":"surface-two-sided-short",p+n*(s*offset),n*double(-s),0,offset*.5});rays.push_back({degenerateFixture?"degenerate-fixture-fallback-tangent-not-grazing":"surface-grazing",p-tangent*(4*h)+n*(s*h*.500001),tangent,0,8*h});}}
    V camera{-9,1.6,0},forward{17,.9,0};forward=forward*(1/length(forward));V right=cross(forward,{0,1,0});right=right*(1/length(right));V up=cross(right,forward);
    for(int y=0;y<32;y++)for(int x=0;x<32;x++){V d=forward+right*((2*(x+.5)/32-1)*8./9)+up*((1-2*(y+.5)/32)*2./3);d=d*(1/length(d));rays.push_back({"camera-primary",camera,d,0,diagonal*2});}
    std::ofstream raw(out/"rays.jsonl"),fail(out/"failures.jsonl");raw<<std::setprecision(17);fail<<std::setprecision(17);if(!raw||!fail)throw std::runtime_error("cannot open ray outputs");
    OpenCPU::Stats model,triangle,sheetModel;std::map<std::string,std::pair<OpenCPU::Stats,OpenCPU::Stats>>groups;uint64_t distanceTests=0,cellGTTests=0,triangleGTTests=0;unsigned bvhChecks=0,bvhFailures=0;double maxDistanceError=0;
    // Cross-check both BVHs against r2 brute-force independent GT on a small,
    // fixed subset. All 4096 full-scene rays still use the complete BVHs.
    // No subset geometry is used for the final queries.
    for(const auto&r:rays){if(bvhChecks>=16)break;uint64_t dummy=0;double a=cells.truth(r,nullptr,dummy),b=mesh.truth(r,&triangles,dummy);double c=OpenCPU::triangleTruth(triangles,r);if(a<-1||b!=c)bvhFailures++;
        // Cell brute-force comparison uses complete occupied-cell geometry.
        long double best=1e100L;for(const auto&box:grid.cells){long double lo=r.low,hi=r.high;if(Tree::slab(box,r,lo,hi))best=std::min(best,lo);}double gt=best==1e100L?-1:double(best);if(a!=gt)bvhFailures++;
        V p=r.o;double dist=cells.distance(p,dummy),brute=1e300;for(const auto&box:grid.cells)brute=std::min(brute,distance2(p,box));maxDistanceError=std::max(maxDistanceError,std::abs(dist-std::sqrt(brute)));bvhChecks++;}
    std::vector<Box>closedBoxes;for(auto&t:closed){Box b;b.add(t.a);b.add(t.b);b.add(t.c);closedBoxes.push_back(b);}std::unique_ptr<Tree>closedGT;if(!closed.empty())closedGT=std::make_unique<Tree>(std::move(closedBoxes));
    for(size_t i=0;i<rays.size();i++){auto&r=rays[i];Result s=march(cells,h,r,4096,distanceTests),c,q=s;if(field)c=trace(*field,r.o,r.d,r.low,r.high,true,512,true,{},true);if(c.hit&&(!q.hit||c.t<q.t))q=c;
        bool unresolved=(s.flags&&!s.hit)||(c.flags&&!c.hit);double sg=cells.truth(r,nullptr,cellGTTests),ct=closedGT?closedGT->truth(r,&closed,triangleGTTests):-1,cg=OpenCPU::nearest(sg,ct),tg=mesh.truth(r,&triangles,triangleGTTests);sheetModel.add(s,sg);
        if(unresolved){model.unresolved++;triangle.unresolved++;groups[r.name].first.unresolved++;groups[r.name].second.unresolved++;q.flags|=16;}else{model.add(q,cg);triangle.add(q,tg);groups[r.name].first.add(q,cg);groups[r.name].second.add(q,tg);}
        std::ostringstream line;line<<std::setprecision(17)<<"{\"id\":"<<i<<",\"kind\":\""<<r.name<<"\",\"o\":";vec(line,r.o);line<<",\"d\":";vec(line,r.d);line<<",\"low\":"<<r.low<<",\"high\":"<<r.high<<",\"result\":["<<q.hit<<","<<q.t<<","<<q.flags<<","<<q.visits<<"],\"sheetResult\":["<<s.hit<<","<<s.t<<","<<s.flags<<"],\"closedResult\":["<<c.hit<<","<<c.t<<","<<c.flags<<"],\"degenerateFixture\":"<<(r.name.find("degenerate-fixture")==0?"true":"false")<<",\"sheetCellGT\":"<<sg<<",\"closedTriangleGT\":"<<ct<<",\"modelGT\":"<<cg<<",\"opaqueTriangleGT\":"<<tg<<"}\n";raw<<line.str();
        if(q.flags||(q.hit?(cg<0||tg<0||std::abs(q.t-cg)>h*1e-6||std::abs(q.t-tg)>h*1e-6):(cg>=0||tg>=0)))fail<<line.str();}
    auto end=Clock::now();PROCESS_MEMORY_COUNTERS pm{};GetProcessMemoryInfo(GetCurrentProcess(),&pm,sizeof(pm));
    std::ofstream summary(out/"summary.json");summary<<std::setprecision(17)<<"{\"status\":\""<<(field?"CPU_FULL_SCENE_MIXED_BDF_PLUS_UDF":"CPU_FULL_SCENE_UDF_CONTROL_NOT_BDF")<<"\",\"bdfTested\":"<<(field?"true":"false")<<",\"closedTriangles\":"<<closed.size()<<",\"sheetTriangles\":"<<sheets.size()<<",\"geometryAltered\":false,\"triangleCount\":"<<triangles.size()<<",\"alphaSemantics\":\"all glTF triangles opaque, two-sided; no alpha mask/blend texture clipping; not material-aware HWRT\",\"geometrySpace\":\"CPU double glTF node-scale world transform; not bitwise Falcor float export\",\"degenerateSATSemantics\":\"zero-area triangle retained as segment/point SAT limit; triangle GT has no isolated crossing\",\"degenerateCount\":"<<grid.degenerate<<",\"cellSpacing\":"<<h<<",\"epsilon\":"<<h*1e-8<<",\"epsilonSemantics\":\"near-cell predicate, tolerance FP possible; not exact occupancy\",\"gridN\":"<<grid.n<<",\"gridLo\":";vec(summary,grid.lo);summary<<",\"boundsLo\":";vec(summary,mesh.nodes[0].box.lo);summary<<",\"boundsHi\":";vec(summary,mesh.nodes[0].box.hi);summary<<",\"SATCandidates\":"<<grid.candidates<<",\"occupiedCells\":"<<grid.cells.size()<<",\"rays\":"<<rays.size()<<",\"budget\":4096,\"modelStats\":";model.emit(summary);summary<<",\"opaqueTriangleStats\":";triangle.emit(summary);
    summary<<",\"sheetVsCell\":";sheetModel.emit(summary);uint64_t bdfDifferent=0;double bdfExcess=0;if(field){for(size_t i=0;i<field->bdf.size();i++){double a=unhalf(field->bdf[i]),b=unhalf(field->sdf[i]);if(a>b+1e-6)bdfDifferent++;bdfExcess=std::max(bdfExcess,a-b);}summary<<",\"closedResolution\":"<<field->n<<",\"closedGridH\":"<<field->h<<",\"closedGridLo\":";vec(summary,field->lo);summary<<",\"closedStrict\":true,\"closedBudget\":512,\"closedBDFNodesAboveSDF\":"<<bdfDifferent<<",\"closedBDFMaxExcess\":"<<bdfExcess;std::ofstream bf(out/"closed-bdf-r16.bin",std::ios::binary),sf(out/"closed-sdf-r16.bin",std::ios::binary);bf.write(reinterpret_cast<char*>(field->bdf.data()),field->bdf.size()*2);sf.write(reinterpret_cast<char*>(field->sdf.data()),field->sdf.size()*2);}
    summary<<",\"groups\":{";bool comma=false;for(auto&g:groups){if(comma)summary<<",";comma=true;summary<<"\""<<g.first<<"\":{\"cell\":";g.second.first.emit(summary);summary<<",\"triangle\":";g.second.second.emit(summary);summary<<"}";}summary<<"},\"bvhBruteForceChecks\":"<<bvhChecks<<",\"bvhFailures\":"<<bvhFailures<<",\"bvhMaxDistanceError\":"<<maxDistanceError<<",\"distanceLeafTests\":"<<distanceTests<<",\"cellGTLeafTests\":"<<cellGTTests<<",\"triangleGTLeafTests\":"<<triangleGTTests<<",\"peakWorkingSetBytes\":"<<pm.PeakWorkingSetSize<<",\"meshBuildSeconds\":"<<std::chrono::duration<double>(meshDone-start).count()<<",\"SATAndCellBVHSeconds\":"<<std::chrono::duration<double>(gridDone-meshDone).count()<<",\"queryAndValidationSeconds\":"<<std::chrono::duration<double>(end-gridDone).count()<<",\"timingMeaning\":\"CPU preparation resource evidence only; no algorithm performance ranking\"}\n";
    std::cout<<"complete="<<triangles.size()<<" cells="<<grid.cells.size()<<" rays="<<rays.size()<<" model FN="<<model.fn<<" FP="<<model.fp<<" unresolved="<<model.unresolved<<(field?" MIXED BDF TESTED":" BDF NOT TESTED")<<"\n";
    return bvhFailures||maxDistanceError>1e-12||model.fn||model.fp?1:0;
}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 2;}
