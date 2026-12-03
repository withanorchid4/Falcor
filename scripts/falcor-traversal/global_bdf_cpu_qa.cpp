// SPDX-License-Identifier: MIT. Correctness only; independent triangle-ray truth, no timing comparison.
#include "../../Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h"
#include <iostream>
#include <fstream>
#include <random>
#include <string>
#include <iomanip>
using namespace GlobalBDF;
void box(std::vector<Triangle>&t,V l,V h){V p[8];for(int i=0;i<8;i++)p[i]={i&1?h.x:l.x,i&2?h.y:l.y,i&4?h.z:l.z};int fs[12][3]={{0,2,3},{0,3,1},{4,5,7},{4,7,6},{0,1,5},{0,5,4},{2,6,7},{2,7,3},{0,4,6},{0,6,2},{1,3,7},{1,7,5}};for(auto&f:fs)t.push_back({p[f[0]],p[f[1]],p[f[2]],{}});}
void sphere(std::vector<Triangle>&t){ // Oriented subdivided octahedron, closed mesh; truth is mesh, not analytic sphere.
    V p[]={{1,0,0},{0,1,0},{-1,0,0},{0,-1,0},{0,0,1},{0,0,-1}};
    std::vector<Triangle> base;for(int i=0;i<4;i++){base.push_back({p[i],p[(i+1)%4],p[4],{}});base.push_back({p[(i+1)%4],p[i],p[5],{}});}
    for(int k=0;k<3;k++){std::vector<Triangle> next;for(auto&a:base){V ab=(a.a+a.b)*.5,bc=(a.b+a.c)*.5,ca=(a.c+a.a)*.5;ab=ab*(1/length(ab));bc=bc*(1/length(bc));ca=ca*(1/length(ca));next.push_back({a.a,ab,ca,{}});next.push_back({ab,a.b,bc,{}});next.push_back({ca,bc,a.c,{}});next.push_back({ab,bc,ca,{}});}base=next;}t.insert(t.end(),base.begin(),base.end());
}
void concave(std::vector<Triangle>&t){ // L prism as exposed voxel faces; exact vertex weld, no internal faces.
    for(int y=0;y<2;y++)for(int x=0;x<2;x++){if(x==1&&y==1)continue;std::vector<Triangle>b;box(b,{double(x)-1,double(y)-1,-.5},{double(x),double(y),.5});
        for(int face=0;face<6;face++){bool skip=(face==2&&y==1&&x==0)||(face==3&&y==0&&x==0)||(face==4&&x==1&&y==0)||(face==5&&x==0&&y==0);if(!skip){t.push_back(b[face*2]);t.push_back(b[face*2+1]);}}}
}
struct Ray {V o,d;double low,high;};
int main(int argc,char**argv){uint32_t resolution=argc>2?uint32_t(std::stoul(argv[2])):40;
    std::ofstream failuresOut(argc>3?argv[3]:"global-bdf-failed-rays.jsonl");
    failuresOut<<std::setprecision(17);
    std::ofstream out(argc>1?argv[1]:"global-bdf-cpu-qa.json");out<<std::setprecision(17);out<<"{\"seed\":1201,\"resolution\":"<<resolution<<",\"cases\":[";bool comma=false;uint32_t failures=0;
    for(std::string name:{"box","two-near-boxes","concave-L","sphere-mesh","thin-closed"}){
        std::vector<Triangle>tris;if(name=="box")box(tris,{-1,-1,-1},{1,1,1});else if(name=="two-near-boxes"){box(tris,{-1,-1,-1},{-.05,1,1});box(tris,{.05,-1,-1},{1,1,1});}else if(name=="concave-L")concave(tris);else if(name=="sphere-mesh")sphere(tris);else box(tris,{-1,-1,-.002},{1,1,.002});
        if(comma)out<<",";comma=true;out<<"{\"name\":\""<<name<<"\"";
        try{Mesh mesh(tris);Field field(mesh,resolution);if(name=="thin-closed")failures++;out<<",\"status\":\"built\",\"corrected\":"<<field.corrected<<",\"missing\":"<<field.missing<<",\"maxHalfError\":"<<field.maxHalfError<<",\"algorithms\":[";
            std::vector<Ray>rays;for(int z=-22;z<=22;z++)for(int y=-22;y<=22;y++)rays.push_back({{-3,y*.05,z*.05},{1,0,0},0,10});
            // Grazing, interior starts, finite segment before/after first surface; fixed random directions.
            rays.push_back({{-3,1.00001,0},{1,0,0},0,10});rays.push_back({{-.5,-.5,0},{1,0,0},0,10});
            rays.push_back({{-3,-.5,0},{1,0,0},0,1.99});rays.push_back({{-3,-.5,0},{1,0,0},0,2.01});rays.push_back({{-3,-.5,0},{1,0,0},2.1,2.2});
            std::mt19937 random(1201);std::uniform_real_distribution<double>uniform(-1,1);for(int i=0;i<500;i++){V d={1,uniform(random)*.5,uniform(random)*.5};d=d*(1/length(d));rays.push_back({{-3,uniform(random),uniform(random)},d,0,10});}
            for(bool bdf:{false,true}){uint32_t fn=0,fp=0,unresolved=0,budget=0,inside=0;double maxError=0;for(auto&ray:rays){auto r=trace(field,ray.o,ray.d,ray.low,ray.high,bdf);double truth=mesh.firstHit(ray.o,ray.d,ray.low,ray.high);if(mesh.inside(ray.o+ray.d*ray.low))inside++;
                { // Full ray/result/truth records, not only failures; actual trace observer below.
                    failuresOut<<"{\"case\":\""<<name<<"\",\"bdf\":"<<bdf<<",\"origin\":["<<ray.o.x<<","<<ray.o.y<<","<<ray.o.z<<"],\"dir\":["<<ray.d.x<<","<<ray.d.y<<","<<ray.d.z<<"],\"tmin\":"<<ray.low<<",\"tmax\":"<<ray.high<<",\"truth\":"<<truth<<",\"result\":["<<r.t<<","<<r.hit<<","<<r.flags<<"],\"steps\":[";
                    bool first=true;trace(field,ray.o,ray.d,ray.low,ray.high,bdf,512,false,[&](double t,double v){if(!first)failuresOut<<",";first=false;failuresOut<<"["<<t<<",";if(std::isfinite(v))failuresOut<<v;else failuresOut<<"null";failuresOut<<"]";});failuresOut<<"]}\n";
                }
                if(r.flags&&!r.hit)unresolved++;if(r.flags&1)budget++;if(r.hit&&truth<0)fp++;if(!r.hit&&truth>=0)fn++;if(r.hit&&truth>=0)maxError=std::max(maxError,std::abs(r.t-truth));}
                if(bdf)out<<",";out<<"{\"bdf\":"<<(bdf?"true":"false")<<",\"rays\":"<<rays.size()<<",\"FN\":"<<fn<<",\"FP\":"<<fp<<",\"unresolved\":"<<unresolved<<",\"budget\":"<<budget<<",\"insideRays\":"<<inside<<",\"maxDepthError\":"<<maxError<<"}";failures+=fn+fp;
            }out<<"]";
        }catch(const std::exception&e){out<<",\"status\":\"rejected\",\"reason\":\""<<e.what()<<"\"";if(name!="thin-closed")failures++;}out<<"}";
    }
    std::vector<Triangle>open;box(open,{-1,-1,-1},{1,1,1});open.pop_back();bool rejected=false;try{Mesh invalid(open);}catch(...){rejected=true;}out<<"],\"openRejected\":"<<(rejected?"true":"false")<<",\"FNFPFailures\":"<<failures<<"}\n";std::cout<<"CPU QA finished, FNFP="<<failures<<", openRejected="<<rejected<<"\n";return failures||!rejected?1:0;
}
