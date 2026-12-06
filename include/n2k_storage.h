/**
 * @file n2k_storage.h
 * @brief Stand-alone settings store: two CRC-protected 256-byte slots in a 512-byte region.
 *
 * Used when the library owns the EEPROM area. Applications with a shared storage
 * service use n2k_persistence.h instead.
 */
#ifndef N2K_STORAGE_H
#define N2K_STORAGE_H
#include "n2k.h"
#ifdef __cplusplus
extern "C" {
#endif
/** @brief Storage access: 512 bytes reserved exclusively for this store. Callbacks return only after
 * completion. write must handle device page boundaries and write-cycle waits. */
typedef struct {
    void *context;
    bool (*read)(void *, uint16_t offset, uint8_t *, size_t);
    bool (*write)(void *, uint16_t offset, const uint8_t *, size_t);
} n2k_storage;
/** @brief Result of n2k_store_load: EMPTY = no valid record (use defaults). */
typedef enum { N2K_STORE_OK, N2K_STORE_EMPTY, N2K_STORE_IO_ERROR } n2k_store_result;
/** @brief Loads the newest valid settings record. */
n2k_store_result n2k_store_load(const n2k_storage *, n2k_settings *);
/** @brief Writes settings into the older slot (power-loss safe: the other slot stays valid). */
bool n2k_store_save(const n2k_storage *, const n2k_settings *);
/** @brief CRC-32 (IEEE, same as zlib.crc32). */
uint32_t n2k_crc32(const uint8_t *, size_t);
#ifdef __cplusplus
}
#endif
#endif
