// WGSL port of Csabix/SDF-Rendering-Engine, revision 26f0621734d318b10ebb8414c6806f8d5cffcf4b.
// Upstream MIT license and verbatim GLSL are in upstream/.
struct Ray { origin: vec4f, direction: vec4f }
@group(0) @binding(0) var<storage, read> rays: array<Ray>;
@group(0) @binding(1) var<storage, read_write> results: array<vec4f>;
@group(0) @binding(2) var<storage, read> houses: array<vec4f>;
const ALGORITHM: u32 = $ALGORITHM;
const EPS: f32 = $EPS;
const WEIGHT: f32 = $WEIGHT;
const MAX_SAMPLES: u32 = 2048u;
const TMAX: f32 = 2000.0;

fn box(p: vec3f, size: vec3f) -> f32 {
    let d = abs(p) - size;
    return min(max(d.x, max(d.y, d.z)), 0.0) + length(max(d, vec3f(0.0)));
}
fn house(p: vec3f) -> f32 {
    let outer = box(p + vec3f(0,0,-2), vec3f(5,4,2.5));
    let inner = box(p + vec3f(0,0,-2), vec3f(4,3,2));
    let door = box(p + vec3f(4.5,0.5,-2), vec3f(1,1,2));
    let window1 = box(p + vec3f(2,0,-2.8), vec3f(0.7,10,1));
    let window2 = box(p + vec3f(-2,0,-2.8), vec3f(0.7,10,1));
    let walls = max(max(max(outer,-inner),-door),-min(window1,window2));
    let p1 = p + vec3f(0,0,-4.5);
    let roof = max(length(p1)-6.0, -p1.z);
    return min(min(walls,roof),p.z);
}
fn sdf(p: vec3f) -> f32 {
    var m = 10000.0;
    // Precomputed original cos/sin translations; no spatial pruning or voxel cache.
    for (var i = 0u; i < 42u; i++) { m = min(m, house(p-houses[i].xyz)); }
    return m;
}

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) gid: vec3u) {
    let id = gid.x;
    if (id >= arrayLength(&rays)) { return; }
    let origin = rays[id].origin.xyz;
    let dir = rays[id].direction.xyz;
    if (ALGORITHM == 9u) {
        results[id] = vec4f(sdf(origin),0,0,0); return;
    }
    var t = 0.0;
    var previous = 0.0;
    var delta = 0.0;
    var previousT = 0.0;
    var omega = 1.2;
    var speculative = false;
    var samples = 0u;
    var retries = 0u;
    var status = -1.0; // -1 budget; -2 nonfinite; 0 finite-domain miss; 1 hit.
    for (var i = 0u; i < MAX_SAMPLES; i++) {
        if (t >= TMAX) { status = 0.0; break; }
        let r = sdf(origin + dir*t);
        samples++;
        if (!isFiniteValue(r) || !isFiniteValue(t)) { status = -2.0; break; }
        if (ALGORITHM == 0u) {
            if (r < EPS) { status = 1.0; break; }
            t += r;
        } else if (ALGORITHM == 1u) {
            // Existing project's w=1.2 / Keinert-style permanent fallback baseline.
            let radius = abs(r);
            let failed = omega > 1.0 && radius + previous < delta;
            if (failed) { delta -= omega*delta; omega = 1.0; retries++; }
            else { delta = r*omega; }
            previous = radius;
            if (!failed && r < EPS) { status = 1.0; break; }
            t += delta;
        } else {
            // Paper Algorithm 3. Retry is counted as a real SDF query.
            if (speculative && delta > previous+r) {
                t = previousT + previous;
                delta = previous;
                speculative = false;
                retries++;
                continue;
            }
            if (r < EPS) { status = 1.0; break; }
            let denominator = delta + previous-r;
            var inferred = 0.0;
            // First query has no previous pair: perform one ordinary step.
            if (denominator > 1e-7) { inferred = r*(delta-previous+r)/denominator; }
            var advance = r + WEIGHT*max(0.0,inferred);
            if (advance >= TMAX-t) { advance = r; }
            previousT = t; previous = r; delta = advance;
            speculative = advance > r;
            t += advance;
        }
    }
    results[id] = vec4f(t,f32(samples),status,f32(retries));
}
fn isFiniteValue(x: f32) -> bool { return abs(x) < 3.402823e38; }
