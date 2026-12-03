// SPDX-License-Identifier: MIT
// Geometry-only second-stage routing on the FROZEN r1 128^3 grid.
#define main first_route_main
#include "global_bdf_open_sponza_route.cpp"
#undef main
int main(int argc,char**argv)try{
    if(argc!=4)throw std::runtime_error("usage: resolve fullraw originalclosedids outdir");std::filesystem::path out(argv[3]);
    std::ifstream f(argv[1],std::ios::binary);std::vector<Triangle>all(262267);for(auto&t:all){double a[9];f.read(reinterpret_cast<char*>(a),72);t={{a[0],a[1],a[2]},{a[3],a[4],a[5]},{a[6],a[7],a[8]}, {}};}if(!f)throw std::runtime_error("short input");
    std::ifstream ids(argv[2],std::ios::binary|std::ios::ate);auto size=ids.tellg();if(size<=0||uint64_t(size)%4)throw std::runtime_error("bad IDs");ids.seekg(0);std::vector<uint32_t>original(size_t(size)/4);ids.read(reinterpret_cast<char*>(original.data()),size);std::vector<Triangle>ts;for(auto i:original){if(i>=all.size())throw std::runtime_error("ID out of range");ts.push_back(all[i]);}Mesh mesh(ts);
    Box frozen=mesh.bounds;V ext=frozen.hi-frozen.lo;double h=std::max({ext.x,ext.y,ext.z})/119;V lo=frozen.lo-V{4*h,4*h,4*h};
    std::vector<uint32_t>parent(ts.size());std::iota(parent.begin(),parent.end(),0);std::function<uint32_t(uint32_t)>find=[&](uint32_t x){while(parent[x]!=x){parent[x]=parent[parent[x]];x=parent[x];}return x;};std::map<std::array<double,3>,uint32_t>incident;
    for(uint32_t i=0;i<ts.size();i++)for(V p:{ts[i].a,ts[i].b,ts[i].c}){auto q=incident.emplace(std::array<double,3>{p.x,p.y,p.z},i);if(!q.second){uint32_t x=find(i),y=find(q.first->second);if(x!=y)parent[std::max(x,y)]=std::min(x,y);}}
    std::map<uint32_t,std::vector<uint32_t>>components;for(uint32_t i=0;i<ts.size();i++)components[find(i)].push_back(i);std::vector<uint32_t>accepted;unsigned transferred=0;std::ofstream records(out/"resolution-routing.jsonl");records<<std::setprecision(17);
    for(auto&c:components){std::vector<Triangle>tri;for(auto i:c.second)tri.push_back(ts[i]);Mesh single(tri);Box box=single.bounds;single.bounds=frozen;bool resolved=false;V witness;uint64_t tests=0;
        int mn[3],mx[3];for(int k=0;k<3;k++){mn[k]=std::max(0,int(std::ceil((box.lo[k]-lo[k])/h))-1);mx[k]=std::min(127,int(std::floor((box.hi[k]-lo[k])/h))+1);}
        for(int z=mn[2];z<=mx[2]&&!resolved;z++)for(int y=mn[1];y<=mx[1]&&!resolved;y++)for(int x=mn[0];x<=mx[0]&&!resolved;x++){V p=lo+V{double(x),double(y),double(z)}*h;if(p.x<box.lo.x||p.x>box.hi.x||p.y<box.lo.y||p.y>box.hi.y||p.z<box.lo.z||p.z>box.hi.z)continue;tests++;double d=single.nearest(p,0,false);bool surface=d<=surfaceRoundoffTolerance(single,p);if(!surface&&d>h*1e-8&&single.inside(p)){resolved=true;witness=p;}}
        if(resolved)for(auto i:c.second)accepted.push_back(original[i]);else transferred+=uint32_t(c.second.size());
        records<<"{\"componentMinTriangleID\":"<<original[c.first]<<",\"triangles\":"<<c.second.size()<<",\"resolved\":"<<(resolved?"true":"false")<<",\"interiorNodeTests\":"<<tests<<",\"witness\":["<<witness.x<<","<<witness.y<<","<<witness.z<<"],\"route\":\""<<(resolved?"closed":"sheet")<<"\"}\n";}
    std::sort(accepted.begin(),accepted.end());std::ofstream output(out/"closed-triangle-ids-u32.bin",std::ios::binary);output.write(reinterpret_cast<char*>(accepted.data()),accepted.size()*4);std::ofstream summary(out/"resolution-summary.json");summary<<std::setprecision(17)<<"{\"rule\":\"freeze r1 bounds/grid; exact same node formula, surface tolerance, inside and d>h*1e-8; no reliable interior node => entire component to sheet; no ray-dependent selection\",\"resolution\":128,\"h\":"<<h<<",\"lo\":["<<lo.x<<","<<lo.y<<","<<lo.z<<"],\"closedBefore\":"<<original.size()<<",\"transferredToSheet\":"<<transferred<<",\"closedAfter\":"<<accepted.size()<<",\"sheetAfter\":"<<all.size()-accepted.size()<<",\"coveragePercent\":100}\n";
    std::cout<<"closed="<<accepted.size()<<" transferred="<<transferred<<" sheet="<<all.size()-accepted.size()<<"\n";return 0;
}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 2;}
