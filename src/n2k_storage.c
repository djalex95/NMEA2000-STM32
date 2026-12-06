/**
 * @file n2k_storage.c
 * @brief Two-slot settings store with CRC and generation counter (see n2k_storage.h).
 */
#include "n2k_storage.h"
#include <string.h>

#define SLOT_SIZE 256u
#define PAYLOAD_SIZE 134u
#define RECORD_SIZE (12u + PAYLOAD_SIZE + 4u)
#define COMMIT 0xA5u
static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1]<<8 | (uint32_t)p[2]<<16 | (uint32_t)p[3]<<24;
}
static void put32(uint8_t *p, uint32_t v) {
    for (unsigned i=0;i<4;i++) p[i]=(uint8_t)(v>>(i*8));
}
uint32_t n2k_crc32(const uint8_t *p, size_t len) {
    uint32_t c=0xFFFFFFFFu;
    while (len--) { c^=*p++; for(unsigned i=0;i<8;i++) c=(c>>1)^((0u-(c&1u))&0xEDB88320u); }
    return ~c;
}
static void encode(uint8_t *p, const n2k_settings *s) {
    memset(p,0,PAYLOAD_SIZE);
    p[0]=s->address; p[1]=s->device_instance; p[2]=s->system_instance; p[3]=s->bank_instance;
    memcpy(p+4,s->description1,strlen(s->description1));
    memcpy(p+69,s->description2,strlen(s->description2));
}
static bool decode(n2k_settings *s, const uint8_t *p) {
    s->address=p[0]; s->device_instance=p[1]; s->system_instance=p[2]; s->bank_instance=p[3];
    memcpy(s->description1,p+4,65); memcpy(s->description2,p+69,65);
    return n2k_settings_valid(s);
}
static bool valid(const uint8_t *r) {
    n2k_settings s;
    return r[255]==COMMIT && memcmp(r,"N2KS",4)==0 && r[4]==1 && r[5]==0 &&
        r[6]==PAYLOAD_SIZE && r[7]==0 &&
        get32(r+RECORD_SIZE-4)==n2k_crc32(r,RECORD_SIZE-4) && decode(&s,r+12);
}
static int newest(const uint8_t *a, const uint8_t *b) {
    bool va=valid(a), vb=valid(b);
    if (!va) return vb ? 1 : -1;
    if (!vb) return 0;
    uint32_t delta=get32(b+8)-get32(a+8);
    return delta!=0 && delta<0x80000000u ? 1 : 0;
}
n2k_store_result n2k_store_load(const n2k_storage *io, n2k_settings *out) {
    uint8_t r[2][SLOT_SIZE];
    if (!io || !io->read || !out || !io->read(io->context,0,r[0],256) ||
        !io->read(io->context,256,r[1],256)) return N2K_STORE_IO_ERROR;
    int current=newest(r[0],r[1]);
    if(current<0) return N2K_STORE_EMPTY;
    (void)decode(out,r[current]+12);
    return N2K_STORE_OK;
}
bool n2k_store_save(const n2k_storage *io, const n2k_settings *s) {
    uint8_t r[2][SLOT_SIZE], record[RECORD_SIZE], verify[RECORD_SIZE], mark=0;
    if (!io || !io->read || !io->write || !n2k_settings_valid(s) ||
        !io->read(io->context,0,r[0],256) || !io->read(io->context,256,r[1],256)) return false;
    int current=newest(r[0],r[1]);
    memset(record,0,sizeof record); memcpy(record,"N2KS",4);
    record[4]=1; record[6]=PAYLOAD_SIZE;
    put32(record+8,current<0 ? 0 : get32(r[current]+8)+1);
    encode(record+12,s);
    if(current>=0 && memcmp(record+12,r[current]+12,PAYLOAD_SIZE)==0) return true;
    put32(record+RECORD_SIZE-4,n2k_crc32(record,RECORD_SIZE-4));
    uint16_t base=current==0 ? 256 : 0;
    /* Invalidate the target marker BEFORE touching its previous record. */
    if(!io->write(io->context,(uint16_t)(base+255),&mark,1) ||
       !io->read(io->context,(uint16_t)(base+255),&mark,1) || mark!=0 ||
       !io->write(io->context,base,record,sizeof record) ||
       !io->read(io->context,base,verify,sizeof verify) ||
       memcmp(record,verify,sizeof record)!=0) return false;
    mark=COMMIT;
    if(!io->write(io->context,(uint16_t)(base+255),&mark,1)) return false;
    mark=0;
    return io->read(io->context,(uint16_t)(base+255),&mark,1) && mark==COMMIT;
}
