// SPDX-License-Identifier: MIT
// Deterministic exact-position connected-component routing, no ray-dependent decisions.
#include "../../Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h"
#include <fstream>
#include <filesystem>
#include <iostream>
#include <iomanip>
#include <string>
using namespace GlobalBDF;
int main(int argc,char**argv)try{
    if(argc!=3)throw std::runtime_error("usage: route full-f64.bin output-dir");std::filesystem::path out(argv[2]);
    std::ifstream f(argv[1],std::ios::binary|std::ios::ate);auto bytes=f.tellg();if(bytes!=262267*72)throw std::runtime_error("require complete raw");f.seekg(0);std::vector<Triangle>ts(size_t(bytes)/72);
    std::vector<uint32_t>parent(ts.size());std::iota(parent.begin(),parent.end(),0);std::function<uint32_t(uint32_t)>find=[&](uint32_t x){while(parent[x]!=x){parent[x]=parent[parent[x]];x=parent[x];}return x;};
    std::map<std::array<double,3>,uint32_t>incident;
    for(uint32_t i=0;i<ts.size();i++){double a[9];f.read(reinterpret_cast<char*>(a),72);ts[i]={{a[0],a[1],a[2]},{a[3],a[4],a[5]},{a[6],a[7],a[8]}, {}};
        for(V p:{ts[i].a,ts[i].b,ts[i].c}){auto q=incident.emplace(std::array<double,3>{p.x,p.y,p.z},i);if(!q.second){uint32_t x=find(i),y=find(q.first->second);if(x!=y)parent[std::max(x,y)]=std::min(x,y);}}}
    std::map<uint32_t,std::vector<uint32_t>>components;for(uint32_t i=0;i<ts.size();i++)components[find(i)].push_back(i);
    std::vector<uint32_t>accepted;std::vector<Triangle>closed;std::map<std::string,unsigned>reasons;std::ofstream records(out/"routing.jsonl");uint32_t acceptedComponents=0;
    for(auto&c:components){std::vector<Triangle>candidate;for(auto i:c.second)candidate.push_back(ts[i]);std::string reason="accepted";
        try{Mesh single(candidate);std::vector<Triangle>joined=closed;joined.insert(joined.end(),candidate.begin(),candidate.end());Mesh combined(joined);closed=std::move(joined);accepted.insert(accepted.end(),c.second.begin(),c.second.end());acceptedComponents++;}
        catch(const std::exception&e){reason=e.what();}reasons[reason]++;records<<"{\"componentMinTriangleID\":"<<c.first<<",\"triangles\":"<<c.second.size()<<",\"route\":\""<<(reason=="accepted"?"closed":"sheet")<<"\",\"reason\":\""<<reason<<"\"}\n";}
    std::sort(accepted.begin(),accepted.end());std::ofstream ids(out/"closed-triangle-ids-u32.bin",std::ios::binary);ids.write(reinterpret_cast<char*>(accepted.data()),accepted.size()*4);ids.close();
    std::ofstream summary(out/"routing-summary.json");summary<<"{\"rule\":\"shared exact-world-position vertex components; ascending minimum original triangle ID; accept only if standalone AND cumulative existing Mesh constructor pass; no geometry repairs; rejected components all sheets\",\"inputTriangles\":"<<ts.size()<<",\"components\":"<<components.size()<<",\"acceptedComponents\":"<<acceptedComponents<<",\"closedTriangles\":"<<accepted.size()<<",\"sheetTriangles\":"<<ts.size()-accepted.size()<<",\"coveragePercent\":100,\"reasons\":{";bool comma=false;for(auto&r:reasons){if(comma)summary<<",";comma=true;summary<<"\""<<r.first<<"\":"<<r.second;}summary<<"},\"selfIntersectionCaveat\":\"existing Mesh checks do not fully detect single-component self-intersection; accepted means existing checks pass, not a new proof\"}\n";
    std::cout<<"components="<<components.size()<<" closed="<<accepted.size()<<" sheets="<<ts.size()-accepted.size()<<"\n";return accepted.empty()?1:0;
}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 2;}
