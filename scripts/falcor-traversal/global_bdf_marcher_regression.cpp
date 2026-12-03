// SPDX-License-Identifier: MIT. Injected-field marcher regression; CPU only, no timing.
// Deliberately includes desired-contract failures in the old marcher. Never adjusts quality gates.
#include "../../Source/RenderPasses/RayTraversalExperiment/GlobalBDF.h"
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>
using namespace GlobalBDF;

static Field fixture() {
    V p[8]; for (int i=0;i<8;++i) p[i]={double(i&1),double((i>>1)&1),double((i>>2)&1)};
    const int faces[12][3]={{0,2,3},{0,3,1},{4,5,7},{4,7,6},{0,1,5},{0,5,4},{2,6,7},{2,7,3},{0,4,6},{0,6,2},{1,3,7},{1,7,5}};
    std::vector<Triangle> triangles; for (auto& f:faces) triangles.push_back({p[f[0]],p[f[1]],p[f[2]],{}});
    Mesh mesh(triangles); Field field(mesh,16);
    // An explicitly injected lattice, not a distance-field construction/mesh quality test.
    field.lo={0,0,0}; field.h=1; return field;
}
static void inject(Field& f,double a,double b) {
    for(uint32_t z=0;z<f.n;++z) for(uint32_t y=0;y<f.n;++y) for(uint32_t x=0;x<f.n;++x) {
        uint16_t v=half(float(a+b*x)); f.sdf[f.index(x,y,z)]=v; f.bdf[f.index(x,y,z)]=v;
    }
}
int main(int argc,char**argv) {
    if(argc!=2){std::cerr<<"usage: global_bdf_marcher_regression output.json\n";return 2;}
    std::ofstream out(argv[1]); if(!out){std::cerr<<"cannot open output\n";return 2;}
    out<<std::setprecision(17)<<"{\"kind\":\"injected-field-contract\",\"cases\":[";
    Field f=fixture(); unsigned failures=0,count=0;
    auto run=[&](const char* name,V o,V d,double low,double high,bool strict,int expectedHit,int expectedFlags,uint32_t budget=512,int expectedSamples=-1){
        for(bool bdf:{false,true}) {
            bool finiteSamples=true,inDomain=true,firstFinite=false;unsigned samples=0;double lastSampleT=-1;
            auto r=trace(f,o,d,low,high,bdf,budget,strict,[&](double t,double v){
                if(!samples)firstFinite=std::isfinite(v);++samples;lastSampleT=t;finiteSamples=finiteSamples&&std::isfinite(v); V p=o+d*t;
                V upper=f.lo+V{15,15,15}*f.h;
                inDomain=inDomain&&p.x>=f.lo.x&&p.x<=upper.x&&p.y>=f.lo.y&&p.y<=upper.y&&p.z>=f.lo.z&&p.z<=upper.z;
            },true);
            auto old=traceReference(f,o,d,low,high,bdf,budget,strict);
            auto defaultResult=trace(f,o,d,low,high,bdf,budget,strict);
            bool defaultReferenceEqual=old.t==defaultResult.t&&old.visits==defaultResult.visits&&old.hit==defaultResult.hit&&old.flags==defaultResult.flags;
            bool passed=defaultReferenceEqual&&(expectedHit<0||r.hit==unsigned(expectedHit))&&(expectedFlags<0||r.flags==unsigned(expectedFlags))&&(expectedSamples<0||samples==unsigned(expectedSamples))&&inDomain;
            if(std::string(name)=="nan-endpoint")passed=passed&&firstFinite&&samples==2&&lastSampleT==2;
            if(std::string(name)=="nan-bracket-midpoint")passed=passed&&firstFinite&&samples>=3&&lastSampleT==2;
            if(r.hit)passed=passed&&r.t>=low&&r.t<=high;
            if(std::string(name)=="adjacent-bracket-stop"){
                double a=18014398509481992.,b=18014398509481988.;
                passed=passed&&samples==3&&std::nextafter(b,a)==a&&r.t>=b&&r.t<=a;
            }
            if(std::string(name)=="external-signed-backstep"){
                // The accepted backward bracket is [2,1.5], crossing linear x=[1,2].
                double root=1.+2./2.5;
                passed=passed&&std::abs(r.t-root)<=.5/33554432.;
            }
            failures+=!passed;if(count++)out<<",";
            out<<"{\"name\":\""<<name<<"\",\"bdf\":"<<(bdf?"true":"false")<<",\"strict\":"<<(strict?"true":"false")
               <<",\"expectedHit\":"<<expectedHit<<",\"expectedFlags\":"<<expectedFlags<<",\"result\":["<<r.t<<","<<r.visits<<","<<r.hit<<","<<r.flags
               <<"],\"defaultReferenceEqual\":"<<(defaultReferenceEqual?"true":"false")<<",\"samples\":"<<samples<<",\"allSamplesFinite\":"<<(finiteSamples?"true":"false")<<",\"allSamplesInDomain\":"<<(inDomain?"true":"false")<<",\"passed\":"<<(passed?"true":"false")<<"}";
        }
    };
    inject(f,2,0);
    run("outside-domain",{-1,16,7},{1,0,0},0,100,false,0,0);
    run("positive-domain-exit",{0,7,7},{1,0,0},0,100,false,0,0);
    run("strict-domain-exit",{0,7,7},{1,0,0},0,100,true,0,16);
    run("finite-positive",{0,7,7},{1,0,0},0,1,false,0,16);
    run("zero-length-positive",{0,7,7},{1,0,0},1,1,false,0,0);
    inject(f,1,-1);
    run("finite-endpoint-zero",{0,7,7},{1,0,0},0,1,false,1,0);
    run("initial-zero",{1,7,7},{1,0,0},0,1,false,1,0);
    inject(f,-1,1);
    run("inside-finite-endpoint-zero",{0,7,7},{1,0,0},0,1,false,1,0);
    run("inside-forward-exit",{0,7,7},{1,0,0},0,10,false,1,0);
    inject(f,0,0);
    run("zero-length-zero",{1,7,7},{1,0,0},0,0,false,1,0);
    inject(f,1,0);
    // At 2^54, a unit step cannot change binary64 t. Record state pending shared CPU/GPU contract.
    run("high-t-no-progress",{-18014398509481984.,7,7},{1,0,0},0,18014398509482016.,false,0,2);
    inject(f,8,0);
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){
        f.sdf[f.index(8,y,z)]=half(-4.f);f.bdf[f.index(8,y,z)]=half(-4.f);
    }
    run("adjacent-bracket-stop",{-18014398509481984.,7,7},{1,0,0},0,18014398509482016.,false,1,8);
    inject(f,2,0);
    run("empty-clipped",{-2,7,7},{1,0,0},0,1,false,0,0,512,0);
    run("singleton-query",{0,7,7},{1,0,0},1,1,true,0,0,512,1);
    run("budget-zero",{0,7,7},{1,0,0},0,10,false,0,1,0,1);
    run("budget-one",{0,7,7},{1,0,0},0,10,false,0,1,1,1);
    run("finite-two-positive-endpoints",{0,7,7},{1,0,0},0,.5,false,0,16);
    inject(f,.005,0);
    run("narrow-epsilon-start",{0,7,7},{1,0,0},1,1+1e-12,false,1,0,512,1);
    inject(f,2,0);
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){f.sdf[f.index(1,y,z)]=half(.005f);f.bdf[f.index(1,y,z)]=half(.005f);}
    run("epsilon-endpoint",{0,7,7},{1,0,0},0,1,false,1,0);
    inject(f,-2,0);
    run("negative-signed-backstep",{0,7,7},{1,0,0},0,10,false,0,16); // initial inside extension stays forward.
    inject(f,2,0);
    // A positive initial sample jumps into a negative region; backward signed step must remain legal.
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){f.sdf[f.index(2,y,z)]=half(-.5f);f.bdf[f.index(2,y,z)]=half(-.5f);}
    run("external-signed-backstep",{0,7,7},{1,0,0},0,10,false,1,8);
    inject(f,2,0);
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){f.sdf[f.index(2,y,z)]=0x7e00;f.bdf[f.index(2,y,z)]=0x7e00;}
    run("nan-endpoint",{0,7,7},{1,0,0},0,2,false,0,2);
    inject(f,2,0);
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){f.sdf[f.index(1,y,z)]=half(-1.f);f.bdf[f.index(1,y,z)]=half(-1.f);}
    run("two-roots-both-endpoints-positive",{0,7,7},{1,0,0},0,2,false,0,16);
    inject(f,8,0);
    for(uint32_t z=0;z<f.n;++z)for(uint32_t y=0;y<f.n;++y){
        for(uint32_t x:{2u,3u}){f.sdf[f.index(x,y,z)]=0x7e00;f.bdf[f.index(x,y,z)]=0x7e00;}
        f.sdf[f.index(4,y,z)]=half(-3.f);f.bdf[f.index(4,y,z)]=half(-3.f);
    }
    run("nan-bracket-midpoint",{0,7,7},{1,0,0},0,4,false,0,2);
    inject(f,2,0);
    f.h=.016806723549962044;
    run("bunny-scale-domain-exit",{-8.61449909210205,0,0},{1,0,0},0,100,false,0,0);
    run("bunny-scale-domain-exit-strict",{-8.61449909210205,0,0},{1,0,0},0,100,true,0,16);
    f.h=1;
    inject(f,2,0);
    run("domain-endpoint-query",{15,7,7},{1,0,0},0,100,false,0,0,512,1);
    f.lo={-.029061230069321133,0,0};f.h=.02876840498395757;
    double upper=f.lo.x+15*f.h;
    run("roundoff-upper-singleton",{upper,0,0},{1,0,0},0,100,false,0,0,512,1);
    run("roundoff-upper-exit",{f.lo.x,0,0},{1,0,0},0,100,false,0,0);
    run("roundoff-upper-strict",{f.lo.x,0,0},{1,0,0},0,100,true,0,16);
    f.lo={0,0,0};f.h=1;
    std::fill(f.sdf.begin(),f.sdf.end(),uint16_t(0x7e00));f.bdf=f.sdf;
    run("nonfinite-field",{1,7,7},{1,0,0},0,10,false,0,2);
    out<<"],\"failures\":"<<failures<<"}\n";std::cout<<"injected field cases="<<count<<" failures="<<failures<<"\n";return failures?1:0;
}
