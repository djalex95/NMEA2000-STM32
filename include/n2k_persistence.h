#ifndef N2K_PERSISTENCE_H
#define N2K_PERSISTENCE_H
#include "n2k.h"
#ifdef __cplusplus
extern "C" {
#endif
#define N2K_SETTINGS_SCHEMA 1u
#define N2K_SETTINGS_ENCODED_SIZE 134u
/* Logical settings only: no medium, addresses, CRC/slots or RTOS dependency.
   The application's shared storage service owns the durable envelope. */
bool n2k_settings_encode(const n2k_settings *, uint8_t *, size_t capacity);
bool n2k_settings_decode(n2k_settings *, uint8_t schema, const uint8_t *, size_t length);
/* Owner context only. After storage completion call existing n2k_settings_saved
   with the captured revision, not the current revision. */
bool n2k_persist_snapshot(const n2k_node *, uint8_t *, size_t, uint32_t *revision);
#ifdef __cplusplus
}
#endif
#endif
