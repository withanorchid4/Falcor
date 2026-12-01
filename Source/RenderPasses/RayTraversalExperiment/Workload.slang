// Diagnostic-only per-invocation counters; never used for traversal decisions.
#ifdef WORKLOAD_DIAGNOSTIC
RWStructuredBuffer<uint> gWorkload;
static uint wc[24];
#define WC(i) wc[i]++
void storeWorkload(uint2 pixel,uint2 dim) { uint base=(pixel.y*dim.x+pixel.x)*24; for(uint i=0;i<24;i++)gWorkload[base+i]=wc[i]; }
#else
#define WC(i)
#endif
