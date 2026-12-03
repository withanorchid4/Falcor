// SPDX-License-Identifier: MIT. Paper Algorithm 3 external signed loop, explicit finite failure states.
// R16F/trilinear field is not formally conservative; flags != 0 and hit=0 are unresolved, NOT certified misses.
// result.y counts main-loop iterations only; excludes initial/endpoint/bisection evaluations.
#ifndef GLOBAL_INTERVAL_FIX
#define GLOBAL_INTERVAL_FIX 0
#endif
#ifndef GLOBAL_MANUAL_INTERPOLATION
#define GLOBAL_MANUAL_INTERPOLATION 0
#endif
cbuffer GlobalFieldCB { uint globalStrict; };
#if GLOBAL_MANUAL_INTERPOLATION
// Optional ideal-FP32 interpolation contract over the SAME stored R16F nodes.
// Hardware filtering remains the default reference; this is not a driver workaround.
float globalManualSampleUV(float3 uv){
    float3 q=clamp(uv*float3(gDims)-.5,float3(0),float3(gDims)-1);
    int3 base=min(int3(floor(q)),int3(gDims)-2);
    precise float3 f=q-float3(base);
    precise float sum=0;
    [unroll] for(uint k=0;k<8;k++){
        int3 delta=int3(k&1,(k>>1)&1,(k>>2)&1);
        precise float c=field.Load(int4(base+delta,0));
        precise float3 w=lerp(1-f,f,float3(delta));
        precise float weight=w.x*w.y*w.z;
        sum+=c*weight;
    }
    return sum;
}
float globalSample(float3 p){return globalManualSampleUV(((p-gLo)/gCell+.5)/float3(gDims));}
#else
float globalSample(float3 p){return field.SampleLevel(field_sampler,((p-gLo)/gCell+.5)/float3(gDims),0);}
#endif
#if !GLOBAL_INTERVAL_FIX
float4 globalHitBracket(float3 o,float3 d,float a,float b,bool insideExit,uint visits,uint flags){
    for(uint k=0;k<24;k++){float m=(a+b)*.5;float r=globalSample(o+d*m);if(!isfinite(r))return float4(0,visits,0,2);
        if((r<0)==insideExit)a=m;else b=m;}
    return float4((a+b)*.5,visits,1,flags);
}
float4 traverse(float3 o,float3 d){
    float low=secondaryTMin,high=secondaryTMax;
    if(!all(isfinite(o))||!all(isfinite(d))||!isfinite(low)||!isfinite(high)||low<0||high<low||abs(length(d)-1)>.0001)return float4(0,0,0,2);
    float3 upper=gLo+(float3(gDims)-1)*gCell;
    for(uint k=0;k<3;k++){if(abs(d[k])<1e-30){if(o[k]<gLo[k]||o[k]>upper[k])return float4(0);}else{
        float a=(gLo[k]-o[k])/d[k],b=(upper[k]-o[k])/d[k];low=max(low,min(a,b));high=min(high,max(a,b));if(low>high)return float4(0);}}
    float t=low+gCell*1e-6;if(t>high)return float4(0,0,0,16);
    float previousT=t,previousR=0;bool initialInside=globalSample(o+d*t)<0;
    // Internal starts are an explicitly separate forward SDF-exit extension, not paper Algorithm 3.
    for(uint i=0;i<512;i++){
        float r=globalSample(o+d*t);uint visits=i+1;if(!isfinite(r))return float4(0,visits,0,2);
        if(abs(r)<gCell*.01)return float4(t,visits,1,0);
        if(i>0&&previousR<0&&r>0){
            if(initialInside)return globalHitBracket(o,d,previousT,t,true,visits,8);
            return globalHitBracket(o,d,t,previousT,false,visits,8);
        }
        float next=t+(initialInside?abs(r):r);previousT=t;previousR=r;
        if(next<low)return float4(0,visits,0,4);
        if(next>high){
            float end=high-gCell*1e-6;if(end<=t)return float4(0,visits,0,16);
            float rEnd=globalSample(o+d*end);if(!isfinite(rEnd))return float4(0,visits,0,2);
            if(r>0&&rEnd<0)return globalHitBracket(o,d,t,end,false,visits,0);
            if(initialInside&&r<0&&rEnd>0)return globalHitBracket(o,d,t,end,true,visits,0);
            // Paper-style experiment: crossing full field boundary terminates as an empirical miss.
            // Strict mode retains unresolved; finite user tmax is always unresolved without bracket.
            return float4(0,visits,0,(globalStrict!=0||high==secondaryTMax)?16:0);
        }
        if(next==t)return float4(0,visits,0,2);t=next;
    }
    return float4(0,512,0,1);
}
#else
// Clamp only trace-local addresses at valid clipped t; never changes the logical interval.
float globalIntervalSample(float3 o,float3 d,float t){
    float3 q=clamp((o+d*t-gLo)/gCell,float3(0),float3(gDims)-1);
    float3 uv=(q+.5)/float3(gDims);
#if GLOBAL_MANUAL_INTERPOLATION
    return globalManualSampleUV(uv);
#else
    return field.SampleLevel(field_sampler,uv,0);
#endif
}
float4 globalIntervalBracket(float3 o,float3 d,float a,float b,float ra,uint visits,uint flags){
    for(uint k=0;k<24;k++){
        float m=a+(b-a)*.5;if(m==a||m==b)break;
        float rm=globalIntervalSample(o,d,m);if(!isfinite(rm))return float4(0,visits,0,2);
        if((rm<0)==(ra<0)){a=m;ra=rm;}else b=m;
    }
    return float4(a+(b-a)*.5,visits,1,flags);
}
float4 traverse(float3 o,float3 d){
    float userMin=secondaryTMin,userMax=secondaryTMax;
    if(!all(isfinite(o))||!all(isfinite(d))||!isfinite(userMin)||!isfinite(userMax)||userMin<0||userMax<userMin||abs(length(d)-1)>.0001)return float4(0,0,0,2);
    float enter=-asfloat(0x7f800000u),exit=asfloat(0x7f800000u);
    float3 upper=gLo+(float3(gDims)-1)*gCell;
    for(uint k=0;k<3;k++){
        if(abs(d[k])<1e-30){if(o[k]<gLo[k]||o[k]>upper[k])return float4(0);}
        else{float a=(gLo[k]-o[k])/d[k],b=(upper[k]-o[k])/d[k];enter=max(enter,min(a,b));exit=min(exit,max(a,b));if(enter>exit)return float4(0);}
    }
    float low=max(userMin,enter),high=min(userMax,exit);if(low>high)return float4(0);
    bool userLimited=userMax<=exit;
    float t=low,r=globalIntervalSample(o,d,t);
    if(!isfinite(r))return float4(0,0,0,2);
    if(abs(r)<gCell*.01)return float4(t,0,1,0);
    // Singleton is one field-predicate query, not a mesh visibility proof.
    if(low==high)return float4(0);
    bool initialInside=r<0;float previousT=t,previousR=0;
    for(uint i=0;i<512;i++){
        uint visits=i+1;
        if(i){r=globalIntervalSample(o,d,t);if(!isfinite(r))return float4(0,visits,0,2);if(abs(r)<gCell*.01)return float4(t,visits,1,0);}
        if(i&&previousR<0&&r>0)return globalIntervalBracket(o,d,previousT,t,previousR,visits,8);
        float next=t+(initialInside?abs(r):r);
        if(!isfinite(next))return float4(0,visits,0,2);
        if(next<low||next>high){
            bool forward=next>high;float end=forward?high:low;
            float re=end==t?r:globalIntervalSample(o,d,end);
            if(!isfinite(re))return float4(0,visits,0,2);
            if(abs(re)<gCell*.01)return float4(end,visits,1,0);
            if((r<0)!=(re<0))return globalIntervalBracket(o,d,t,end,r,visits,0);
            return float4(0,visits,0,forward?((globalStrict!=0||userLimited)?16:0):4);
        }
        if(next==t)return float4(0,visits,0,2);
        previousT=t;previousR=r;t=next;
    }
    return float4(0,512,0,1);
}
#endif
