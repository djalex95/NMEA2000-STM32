/**
 * @file n2k_persistence.c
 * @brief Settings encoding for application-owned storage (see n2k_persistence.h).
 */
#include "n2k_persistence.h"
#include <string.h>
bool n2k_settings_encode(const n2k_settings *s,uint8_t *p,size_t cap) {
    if(!s || !p || cap<N2K_SETTINGS_ENCODED_SIZE || !n2k_settings_valid(s))return false;
    memset(p,0,N2K_SETTINGS_ENCODED_SIZE);p[0]=s->address;p[1]=s->device_instance;p[2]=s->system_instance;p[3]=s->bank_instance;
    memcpy(p+4,s->description1,strlen(s->description1));memcpy(p+69,s->description2,strlen(s->description2));return true;
}
bool n2k_settings_decode(n2k_settings *out,uint8_t schema,const uint8_t *p,size_t len) {
    if(!out || !p || schema!=N2K_SETTINGS_SCHEMA || len!=N2K_SETTINGS_ENCODED_SIZE)return false;
    n2k_settings s={0};s.address=p[0];s.device_instance=p[1];s.system_instance=p[2];s.bank_instance=p[3];
    memcpy(s.description1,p+4,65);memcpy(s.description2,p+69,65);
    if(!n2k_settings_valid(&s))return false;
    *out=s;return true;
}
bool n2k_persist_snapshot(const n2k_node *n,uint8_t *p,size_t cap,uint32_t *revision) {
    if(!n || !revision || n->state!=N2K_READY || !n->settings_dirty || !n2k_settings_encode(&n->settings,p,cap))return false;
    *revision=n->revision;return true;
}
