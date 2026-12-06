/**
 * @file n2k_m24c04.c
 * @brief M24C04 EEPROM adapter (see n2k_m24c04.h).
 */
#include "n2k_m24c04.h"
static bool valid(const n2k_m24c04 *e, uint16_t offset, size_t count) {
    return e && e->base_address>=0x50 && e->base_address<=0x56 &&
        !(e->base_address&1) && offset<=512 && count<=512u-offset;
}
bool n2k_m24c04_read(void *ctx, uint16_t offset, uint8_t *out, size_t count) {
    n2k_m24c04 *e=ctx;
    if(!valid(e,offset,count) || !e->read || (!out && count)) return false;
    while(count) {
        size_t take=256u-(offset&255u); if(take>count) take=count;
        uint8_t device=(uint8_t)(e->base_address|((offset>>8)&1));
        if(!e->read(e->context,device,(uint8_t)offset,out,take)) return false;
        offset+=(uint16_t)take; out+=take; count-=take;
    }
    return true;
}
bool n2k_m24c04_write(void *ctx, uint16_t offset, const uint8_t *in, size_t count) {
    n2k_m24c04 *e=ctx;
    if(!valid(e,offset,count) || !e->write || !e->ready || (!in && count)) return false;
    while(count) {
        size_t take=16u-(offset&15u); if(take>count) take=count;
        uint8_t device=(uint8_t)(e->base_address|((offset>>8)&1));
        if(!e->write(e->context,device,(uint8_t)offset,in,take) || !e->ready(e->context,device)) return false;
        offset+=(uint16_t)take; in+=take; count-=take;
    }
    return true;
}
n2k_storage n2k_m24c04_storage(n2k_m24c04 *e) {
    n2k_storage io={e,n2k_m24c04_read,n2k_m24c04_write}; return io;
}
