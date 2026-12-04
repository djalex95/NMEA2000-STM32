#ifndef N2K_STM32_HAL2_H
#define N2K_STM32_HAL2_H
#include "n2k_m24c04.h"
#include "stm32c5xx_hal.h"
#include "stm32c5xx_hal_fdcan.h"
#include "stm32c5xx_hal_i2c.h"
bool n2k_hal2_send(void *fdcan_handle, const n2k_frame *);
bool n2k_hal2_cancel(void *fdcan_handle);
/* Pull one valid classic extended data frame, discarding other frame types.
 * May be called from the CAN RX ISR; pass its result to the FreeRTOS RX queue.
 * Hardware clocks, 250 kbit/s, filter, start, IRQ setup belong to the board. */
bool n2k_hal2_receive(hal_fdcan_handle_t *, n2k_frame *);
bool n2k_hal2_eeprom_read(void *, uint8_t, uint8_t, uint8_t *, size_t);
bool n2k_hal2_eeprom_write(void *, uint8_t, uint8_t, const uint8_t *, size_t);
bool n2k_hal2_eeprom_ready(void *, uint8_t);
#endif
