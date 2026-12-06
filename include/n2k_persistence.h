/**
 * @file n2k_persistence.h
 * @brief Encoding of the node settings for an application-owned storage service.
 */
#ifndef N2K_PERSISTENCE_H
#define N2K_PERSISTENCE_H
#include "n2k.h"
#ifdef __cplusplus
extern "C" {
#endif
/** @brief Schema number of the encoded settings. */
#define N2K_SETTINGS_SCHEMA 1u
/** @brief Size of the encoded settings in bytes. */
#define N2K_SETTINGS_ENCODED_SIZE 134u
/** @brief Encodes settings into @p capacity bytes (false if invalid or too small).
 * Logical settings only: no medium, addresses, CRC/slots or RTOS dependency.
   The application's shared storage service owns the durable envelope. */
bool n2k_settings_encode(const n2k_settings *, uint8_t *, size_t capacity);
/** @brief Decodes settings of @p schema; false for unknown schema, wrong length or invalid content. */
bool n2k_settings_decode(n2k_settings *, uint8_t schema, const uint8_t *, size_t length);
/** @brief Encodes the current settings and returns their revision (false if not READY, nothing to save or buffer too small).
 * Owner context only. After storage completion call existing n2k_settings_saved
   with the captured revision, not the current revision. */
bool n2k_persist_snapshot(const n2k_node *, uint8_t *, size_t, uint32_t *revision);
#ifdef __cplusplus
}
#endif
#endif
