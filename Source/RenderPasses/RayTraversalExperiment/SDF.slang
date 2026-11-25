float distance_cells(float3 p)
{
    float3 uv=((p-LO)/CELL+0.5)/float3(gDims);
    return field.SampleLevel(field_sampler,uv,0)*255.0-1.0;
}
float4 traverse(float3 origin,float3 dir)
{
    float3 aa=(LO-origin)/dir;
    float3 bb=(LO+(float3(gDims)-1)*CELL-origin)/dir;
    float3 near=min(aa,bb),far=max(aa,bb);
    float t=max(0.0,max(near.x,max(near.y,near.z)));
    float end=min(far.x,min(far.y,far.z));
    uint steps=0;float hit=0;
#if ALGORITHM == 0
    for(uint i=0;i<512;i++)
    {
        if(t>=end)break;
        steps=i+1;
        float d=distance_cells(origin+dir*t);
        if(d<0.05){hit=1;break;}
        t+=d*CELL;
    }
    return float4(t,float(steps),hit,steps==512 && hit==0 && t<end?2:0);
#else
    float omega=SDF_OMEGA,previousRadius=0,stepLength=0;
    bool fellBack=false;
    for(uint i=0;i<512;i++)
    {
        if(t>=end)break;
        steps=i+1;
        float signedRadius=distance_cells(origin+dir*t)*CELL;
        float radius=abs(signedRadius);
        bool failed=omega>1 && radius+previousRadius<stepLength;
        if(failed){stepLength-=omega*stepLength;omega=1;fellBack=true;}
        else stepLength=signedRadius*omega;
        previousRadius=radius;
        if(!failed && signedRadius<CELL*.05){hit=1;break;}
        t+=stepLength;
    }
    return float4(t,float(steps),hit,(fellBack?1:0)+(steps==512 && hit==0 && t<end?2:0));
#endif
}
