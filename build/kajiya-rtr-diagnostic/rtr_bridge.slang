// Diagnostic Falcor scene/material bridge for pinned Kajiya RTR (MIT).
// Native BRDF, reservoir, resolve and filter bodies are generated separately.
#if KAJIYA_RTDGI && KAJIYA_CACHE
cbuffer KajiyaRTRCB {
    float4x4 gRtrInvProjection;
    float4x4 gRtrInvView;
    float4x4 gRtrPrevInvView;
    uint gRtrHistoryValid;
    uint gRtrReuseDiffuse;
}
RWTexture2D<float4> gRtrPacked;
RWTexture2D<float4> gRtrCandidate0,gRtrCandidate1,gRtrCandidate2;
RWTexture2D<uint> gRtrRngOut,gRtrRngHistory;
RWTexture2D<float4> gRtrRadianceOut,gRtrRadianceHistory,gRtrOriginOut,gRtrOriginHistory,gRtrRayOut,gRtrRayHistory,gRtrNormalOut,gRtrNormalHistory;
RWTexture2D<uint2> gRtrReservoirOut,gRtrReservoirHistory;
RWTexture2D<float> gRtrInvalidity;
RWTexture2D<float3> gRtrResolved;
RWTexture2D<float2> gRtrRayLengthOut;
Texture2D<float2> gRtrRayLengthHistory;
Texture2D<float4> gRtrDisplayHistory;
RWTexture2D<float4> gRtrDisplayOut;
RWTexture2D<float3> gRtrCleaned;
RWTexture2D<float3> gRtrBrdfLutOut;
Texture2D<float3> gRtrBrdfLut;
SamplerState gRtrLinearSampler;
StructuredBuffer<uint> gRtrRankingTile,gRtrScramblingTile,gRtrSobol;

// Names match the pinned native source; their scope is confined to this port.
namespace KajiyaRTR {
float rtrSelect(bool b,float a,float c){return b?a:c;}
float2 rtrSelect(bool b,float2 a,float2 c){return b?a:c;}
float3 rtrSelect(bool b,float3 a,float3 c){return b?a:c;}
float4 rtrSelect(bool b,float4 a,float4 c){return b?a:c;}
uint rtrSelect(bool b,uint a,uint c){return b?a:c;}
int rtrSelect(bool b,int a,int c){return b?a:c;}
uint2 rtrSelect(bool b,uint2 a,uint2 c){return b?a:c;}
int2 rtrSelect(bool b,int2 a,int2 c){return b?a:c;}
float4 rtrSelect(bool4 b,float4 a,float4 c){return float4(b.x?a.x:c.x,b.y?a.y:c.y,b.z?a.z:c.z,b.w?a.w:c.w);}
float4 get_uv(int2 p,float4 size){return float4((float2(p)+.5f)*size.zw,0.f,0.f);}
// Overloads below deliberately return float2, as in native uv.hlsl.
float2 rtrUV(int2 p,float4 size){return (float2(p)+.5f)*size.zw;}
float2 rtrUV(float2 p,float4 size){return (p+.5f)*size.zw;}
float2 uv_to_cs(float2 uv){return (uv-.5f)*float2(2.f,-2.f);}
float2 cs_to_uv(float2 cs){return cs*float2(.5f,-.5f)+.5f;}
float4 rtrFullSize(){return float4(float2(gKrtDim),1.f/float2(gKrtDim));}
float4 rtrHalfSize(){return float4(float2(gKrtHalfDim),1.f/float2(gKrtHalfDim));}
uint hash1(uint x){return krtHash1(x);}
uint hash2(uint2 x){return krtHash2(x);}
uint hash3(uint3 x){return krtHash3(x);}
uint hash1_mut(inout uint x){uint r=x;x=krtHash1(x);return r;}
float uint_to_u01_float(uint v){return krtU01(v);}
float2 unpack_2x16f_uint(uint v){return krtUnpackHalf2(v);}
uint pack_2x16f_uint(float2 v){return krtPackHalf2(v);}
float3 get_eye_position(){return gScene.camera.getPosition();}
float3 get_prev_eye_position(){return mul(gRtrPrevInvView,float4(0.f,0.f,0.f,1.f)).xyz;}
float3 direction_view_to_world(float3 v){return mul(gRtrInvView,float4(v,0.f)).xyz;}
float3 direction_world_to_view(float3 v){return mul(gScene.camera.data.viewMat,float4(v,0.f)).xyz;}
float3 position_world_to_view(float3 v){return mul(gScene.camera.data.viewMat,float4(v,1.f)).xyz;}
float3 position_view_to_world(float3 v){return mul(gRtrInvView,float4(v,1.f)).xyz;}
float3 position_world_to_sample(float3 v){float4 c=mul(gKrtViewProj,float4(v,1.f));return c.xyz/c.w;}
float depth_to_view_z(float v){return -rcp(v);}
struct RtrViewConstants {
    float4x4 clip_to_view,view_to_clip,view_to_sample,clip_to_prev_clip,world_to_view,view_to_world;
};
struct RtrFrameConstants {RtrViewConstants view_constants;uint frame_index;float pre_exposure_delta;};
RtrFrameConstants rtrFrame(){
    RtrFrameConstants f;
    f.frame_index=gKrtFrame;f.pre_exposure_delta=1.f;
    f.view_constants.clip_to_view=gRtrInvProjection;
    f.view_constants.view_to_clip=gScene.camera.data.projMat;
    f.view_constants.view_to_sample=gScene.camera.data.projMat;
    f.view_constants.clip_to_prev_clip=mul(gKrtPreviousViewProj,mul(gRtrInvView,gRtrInvProjection));
    f.view_constants.world_to_view=gScene.camera.data.viewMat;
    f.view_constants.view_to_world=gRtrInvView;return f;
}
struct ViewRayContext {
    float3 pos;float2 uv;float4 ray_hit_cs;
    float3 ray_hit_ws(){return pos;}
    float3 ray_hit_vs(){return position_world_to_view(pos);}
    float3 ray_dir_ws(){return primaryRayDirection(uint2(uv*float2(gKrtDim)));}
    float3 ray_dir_vs(){return direction_world_to_view(ray_dir_ws());}
    float3 biased_secondary_ray_origin_ws(){return pos-ray_dir_ws()*(length(ray_hit_vs())+length(pos))*1e-4f;}
    float3 biased_secondary_ray_origin_ws_with_normal(float3 n){float3 a=abs(pos);float m=max(max(a.x,a.y),max(a.z,-ray_hit_vs().z));return pos+(n-ray_dir_ws())*max(1e-4f,m*1e-6f);}
    static ViewRayContext from_uv_and_depth(float2 uv,float depth){
        ViewRayContext v;v.uv=uv;v.pos=krtPositionFromDepth(uint2(uv*float2(gKrtDim)),max(depth,1e-20f));
        v.ray_hit_cs=mul(gKrtViewProj,float4(v.pos,1.f));v.ray_hit_cs/=v.ray_hit_cs.w;return v;
    }
    static ViewRayContext from_uv(float2 uv){return from_uv_and_depth(uv,1.f);}
    static ViewRayContext from_uv_and_biased_depth(float2 uv,float depth){
        ViewRayContext v=from_uv_and_depth(uv,depth);v.pos=krtBiasedDepthPosition(v.pos);return v;
    }
};
struct GbufferData {float3 albedo,normal,emissive,specular_f0;float roughness,metalness;};
struct GbufferDataPacked {
    uint4 data0;
    static GbufferDataPacked from_uint4(uint4 d){GbufferDataPacked p;p.data0=d;return p;}
    GbufferData unpack(){
        GbufferData g;g.albedo=krtUnpackColor(data0.x);g.normal=krtUnpackNormal(data0.y);
        float2 rm=krtUnpackHalf2(data0.z);g.roughness=rm.x*rm.x;g.metalness=0.f;
        g.specular_f0=krtUnpackRGB9E5(data0.w);g.emissive=0.f;return g;
    }
    float3 unpack_normal(){return krtUnpackNormal(data0.y);}
};
float4 blue_noise_for_pixel(uint2 p,uint frame){return krtBlueNoise(p,frame);}
float blue_noise_sampler(uint x,uint y,uint frame,uint dim){
    x&=127u;y&=127u;frame&=255u;dim&=255u;
    uint ranked=frame^gRtrRankingTile[dim+(x+y*128u)*8u];
    uint value=gRtrSobol[dim+ranked*256u]^gRtrScramblingTile[(dim%8u)+(x+y*128u)*8u];
    return (.5f+value)/256.f;
}
// KAJIYA_RTR_NATIVE_COMMON_INSERT

float3 rtrFoldedWo(float3 wo){
    if(wo.z<0.f){wo.z*=-.25f;wo=normalize(wo);}return wo;
}
float3 rtrAnalyticDirect(ShadingData sd,GbufferData g,float3 viewDirection,inout uint rng){
    float3 result=0.f;
#if USE_ANALYTIC_LIGHTS
    float3x3 basis=build_orthonormal_basis(g.normal);
    float3 wo=mul(viewDirection,basis);
    LayeredBrdf brdf=LayeredBrdf::from_gbuffer_ndotv(g,wo.z);
    for(uint i=0;i<gScene.getLightCount();++i){
        // Native saved-path dimensions, independent of receiving pixel/frame.
        float2 u;u.x=uint_to_u01_float(hash1_mut(rng));u.y=uint_to_u01_float(hash1_mut(rng));
        LightData source=gScene.getLight(i);AnalyticLightSample light;bool valid=false;
        switch(LightType(source.type)){
        case LightType::Directional:valid=sampleDirectionalLight(sd.posW,source,light);break;
        case LightType::Distant:valid=sampleDistantLight(sd.posW,source,u,light);break;
        case LightType::Point:valid=samplePointLight(sd.posW,source,light);break;
        case LightType::Rect:valid=sampleRectAreaLight(sd.posW,source,u,light);break;
        case LightType::Disc:valid=sampleDiscAreaLight(sd.posW,source,u,light);break;
        case LightType::Sphere:valid=sampleSphereAreaLight(sd.posW,source,u,light);break;
        }
        if(!valid)continue;
        float endpoint=light.distance<kMaxLightDistance?light.distance-max(1e-4f,light.distance*1e-6f):1e4f;
        if(endpoint<=1e-4f)continue;
        RayDesc shadow;shadow.Origin=sd.posW;shadow.Direction=light.dir;shadow.TMin=1e-4f;shadow.TMax=endpoint;
        ShadowRayPayload payload={};payload.visible=false;
        TraceRay(gScene.rtAccel,RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH|RAY_FLAG_SKIP_CLOSEST_HIT_SHADER,0xff,1,rayTypeCount,1,shadow,payload);
        float3 wi=mul(light.dir,basis);
        if(payload.visible)result+=brdf.evaluate(wo,wi)*max(0.f,wi.z)*light.Li;
    }
#endif
    return result;
}
float3 rtrTriangleDirect(ShadingData sd,float3 normal,float3 rho,inout uint rng){
    float3 result=0.f;
#if USE_EMISSIVE_LIGHTS
    float2 u;u.x=uint_to_u01_float(hash1_mut(rng));u.y=uint_to_u01_float(hash1_mut(rng));
    for(uint i=0;i<gScene.lightCollection.getActiveTriangleCount();++i){
        EmissiveTriangle tri=gScene.lightCollection.getTriangle(gScene.lightCollection.activeTriangles[i]);
        float su=sqrt(u.x);float b0=1.f-su,b1=u.y*su;float3 bary=float3(1.f-b0-b1,b0,b1);
        float3 p=tri.posW[0]*bary.x+tri.posW[1]*bary.y+tri.posW[2]*bary.z;
        float3 crossN=cross(tri.posW[1]-tri.posW[0],tri.posW[2]-tri.posW[0]);
        float area2=length(crossN),dist2=dot(p-sd.posW,p-sd.posW);
        if(!(area2>0.f)||!(dist2>9e-8f))continue;
        float distance=sqrt(dist2);if(distance-2e-4f<=1e-4f)continue;
        float3 direction=(p-sd.posW)/distance;
        float toPsa=.5f*area2*max(0.f,dot(crossN/area2,-direction))*max(0.f,dot(normal,direction))/(dist2*M_PI);
        if(!(toPsa>0.f))continue;
        RayDesc shadow;shadow.Origin=sd.posW;shadow.Direction=direction;shadow.TMin=1e-4f;shadow.TMax=distance-2e-4f;
        ShadowRayPayload payload={};payload.visible=false;
        TraceRay(gScene.rtAccel,RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH|RAY_FLAG_SKIP_CLOSEST_HIT_SHADER,0xff,1,rayTypeCount,1,shadow,payload);
        if(payload.visible)result+=gScene.materials.evalEmissive(tri.materialID,tri.getTexCoord(bary))*toPsa;
    }
#endif
    return result*lerp(rho,float3(1.f),.04f);
}
struct RtrTraceResult {float3 total_radiance;float hit_t;float3 hit_normal_vs;};
RtrTraceResult do_the_thing(uint2 px,float3 normal,float roughness,inout uint rng,RayDesc ray){
    RtrTraceResult r;r.total_radiance=0.f;r.hit_t=1e4f;r.hit_normal_vs=-direction_world_to_view(ray.Direction);
    ProbeRayPayload payload={};payload.hitT=-1.f;
    TraceRay(gScene.rtAccel,RAY_FLAG_NONE,0xff,0,rayTypeCount,0,ray,payload);
    if(payload.hitT<0.f){r.total_radiance=evaluateProbeMiss(ray.Direction);return r;}
    ShadingData b=loadTriangleSurface(HitInfo(payload.hit),ray.Direction);
    if(!validSurface(b))return r;
    b.mtl.setDoubleSided(true);
    float coneWidth;
    let material=gScene.materials.getMaterialInstance(b,rtrSecondaryTextureSampler(HitInfo(payload.hit),ray.Direction,length(ray.Origin-get_eye_position()),roughness,payload.hitT,gKrtDim,coneWidth));
    let properties=material.getProperties(b);
    float3 rho=properties.diffuseReflectionAlbedo;
    GbufferData secondary;
    secondary.albedo=rho;secondary.normal=properties.guideNormal;secondary.specular_f0=properties.specularReflectance;
    secondary.metalness=0.f;secondary.emissive=0.f;
    // Native USE_HEAVY_BIAS=1: A's alpha biases B's alpha toward one.
    secondary.roughness=lerp(properties.roughness*properties.roughness,1.f,roughness);
    float3 local=(kjIsSampledEmitter(HitInfo(payload.hit))?float3(0.f):kjSurfaceEmission(b,properties.emission))+rtrAnalyticDirect(b,secondary,-ray.Direction,rng);
    float2 uv=krtUV(b.posW,gKrtViewProj);bool screen=all(uv>=0.f)&&all(uv<1.f);
    if(screen){
        uint2 q=min(uint2(uv*float2(gKrtDim)),gKrtDim-1u);
        float3 screenNormal=krtPrimaryNormal(q);
        screen=gKrtDepth[q]>0.f && abs(rcp(gKrtDepth[q])/krtDepth(b.posW)-1.f)<.005f && dot(screenNormal,-ray.Direction)>0.f && dot(screenNormal,properties.guideNormal)>.7f;
        if(screen)local+=rho*gKrtSpatialFiltered[q].xyz;
    }
    if(!screen){
        local+=rtrTriangleDirect(b,properties.guideNormal,rho,rng);
        float3 cached;
        bool cachedValid;
        if(coneWidth<.1f)cachedValid=kjLookupStochastic(ray.Origin,b.posW,properties.guideNormal,1u,false,rng,cached);
        else {
            // Native select eagerly evaluates its jitter expression even when disabled.
            hash1_mut(rng);hash1_mut(rng);hash1_mut(rng);
            cachedValid=kjLookup(ray.Origin,b.posW,properties.guideNormal,1u,false,rng,cached);
        }
        if(cachedValid)local+=rho*cached;
    }
    r.total_radiance=finiteRadiance(local,3u);r.hit_t=payload.hitT;r.hit_normal_vs=direction_world_to_view(properties.guideNormal);return r;
}
}
#endif
