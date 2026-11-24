// Original adaptation of Keinert et al. (2014), Section 3.1 / Listing 2.
// All marching radii/steps are in world units; the texture decode is unchanged.
    var steps=0u; var hit=0.0;
    var omega=INITIAL_OMEGA;
    var previous_radius=0.0;
    var step_length=0.0;
    var fell_back=false;
    var candidate_error=1e30;
    var candidate_t=t;
    for(var i=0u;i<512u;i++) {
        if(t>=end) {break;}
        steps=i+1u;
        let signed_radius=distance_cells(origin+dir*t)*CELL;
        let radius=abs(signed_radius);
        let sor_fail=omega>1.0 && radius+previous_radius<step_length;
        if(sor_fail) {
            // Listing 2: subtract omega times the previous attempted step.
            step_length-=omega*step_length;
            omega=1.0;
            fell_back=true;
        } else {
            step_length=signed_radius*omega;
        }
        previous_radius=radius;
        if(SCREEN_SPACE) {
            let error=radius/max(t,1e-6);
            if(!sor_fail && error<candidate_error) {
                candidate_error=error;
                candidate_t=t;
            }
            if(!sor_fail && error<PIXEL_RADIUS) {hit=1.0;break;}
        } else {
            // Same signed hit threshold as the existing Godot-style baseline.
            if(!sor_fail && signed_radius<CELL*0.05) {hit=1.0;break;}
        }
        t+=step_length;
    }
    if(SCREEN_SPACE && hit>0.0) {t=candidate_t;}
    let exhausted=steps==512u && hit==0.0 && t<end;
    // w: bit 0 = fallback, bit 1 = exhausted. Adds no extra output buffer.
    let flags=select(0.0,1.0,fell_back)+select(0.0,2.0,exhausted);
    output[id.y*WIDTH+id.x]=vec4<f32>(t,f32(steps),hit,flags);
}
