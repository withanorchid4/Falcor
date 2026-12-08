#ifndef RESULT_STATUS_SLANG
#define RESULT_STATUS_SLANG

// Consumer status only; result.w has algorithm-specific meanings.
// ID17 non-normal states take priority over result.z (even for mixed flags).
// Other algorithms retain their existing bit-2 display/diagnostic semantics.
uint resultStatus(uint algorithm, float4 result)
{
    uint flags = uint(result.w);
    if (algorithm == 17u)
    {
        if ((flags & 16u) != 0u) return 16u; // Unresolved, not a proven miss.
        if ((flags & 4u) != 0u) return 4u;   // Invalid/safety rejection.
    }
    if ((flags & 2u) != 0u) return 2u;       // Existing budget indication.
    return 0u;                              // Normal hit/miss uses result.z.
}

#endif
