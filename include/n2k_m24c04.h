#ifndef N2K_M24C04_H
#define N2K_M24C04_H
#include "n2k_storage.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Callbacks use UNshifted 7-bit I2C device addresses and an 8-bit memory
 * address. write waits for completion; ready waits for EEPROM ACK, bounded.
 * Board code owns I2C mutex, WP pin and timeout policy. */
typedef struct {
    void *context;
    uint8_t base_address; /* 0x50, 0x52, 0x54 or 0x56 (E2/E1); A8 occupies bit 0 */
    bool (*read)(void *, uint8_t device, uint8_t memory, uint8_t *, size_t);
    bool (*write)(void *, uint8_t device, uint8_t memory, const uint8_t *, size_t);
    bool (*ready)(void *, uint8_t device);
} n2k_m24c04;
bool n2k_m24c04_read(void *, uint16_t, uint8_t *, size_t);
bool n2k_m24c04_write(void *, uint16_t, const uint8_t *, size_t);
n2k_storage n2k_m24c04_storage(n2k_m24c04 *);
#ifdef __cplusplus
}
#endif
#endif
