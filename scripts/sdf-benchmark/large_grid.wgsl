// Only storage is split; this remains one grid with one cell size and one field.
const SEED_SPLIT:u32=$SEED_SPLITu;
@group(0) @binding(8) var<storage,read> source_high:array<u32>;
@group(0) @binding(9) var<storage,read_write> destination_high:array<u32>;
fn read_seed(i:u32)->u32 {
    if(i<SEED_SPLIT) {return source[i];}
    return source_high[i-SEED_SPLIT];
}
fn write_seed(i:u32,v:u32) {
    if(i<SEED_SPLIT) {destination[i]=v;} else {destination_high[i-SEED_SPLIT]=v;}
}
fn read_occupied(i:u32)->u32 {return (atomicLoad(&occupied[i/32u])>>(i%32u))&1u;}
fn write_occupied(i:u32,v:u32) {
    if(v==0u) {
        if(i%32u==0u) {atomicStore(&occupied[i/32u],0u);}
    } else {atomicOr(&occupied[i/32u],1u<<(i%32u));}
}
