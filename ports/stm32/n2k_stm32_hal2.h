/**
 * @file n2k_stm32_hal2.h
 * @brief CAN and M24C04 adapters for STM32C5 (ST HAL2).
 */
#ifndef N2K_STM32_HAL2_H
#define N2K_STM32_HAL2_H
#include "n2k_m24c04.h"
#include "stm32c5xx_hal.h"
#include "stm32c5xx_hal_fdcan.h"
#include "stm32c5xx_hal_i2c.h"
/** @brief n2k_callbacks::send for FDCAN (context = hal_fdcan_handle_t *). */
bool n2k_hal2_send(void *fdcan_handle, const n2k_frame *);
/**
 * @brief True while any FDCAN TX buffer still holds a frame.
 *
 * Use this instead of HAL_FDCAN_GetTxBufferMessageStatus(.., HAL_FDCAN_TX_BUFFER_ALL):
 * HAL2 2.1.0 reports PENDING there only if ALL buffers are pending, so one frame
 * still waiting reads as "not pending" (e.g. lost reply before a reset).
 */
bool n2k_hal2_tx_pending(void *fdcan_handle);
/** @brief n2k_callbacks::cancel_tx: aborts pending TX buffers; true once nothing is pending. */
bool n2k_hal2_cancel(void *fdcan_handle);
/** @brief Pull one valid classic extended data frame, discarding other frame types.
 * May be called from the CAN RX ISR; pass its result to the FreeRTOS RX queue.
 * Hardware clocks, 250 kbit/s, filter, start, IRQ setup belong to the board. */
bool n2k_hal2_receive(hal_fdcan_handle_t *, n2k_frame *);
/** @brief n2k_m24c04::read via HAL2 I2C (context = hal_i2c_handle_t *). */
bool n2k_hal2_eeprom_read(void *, uint8_t, uint8_t, uint8_t *, size_t);
/** @brief n2k_m24c04::write via HAL2 I2C. */
bool n2k_hal2_eeprom_write(void *, uint8_t, uint8_t, const uint8_t *, size_t);
/** @brief n2k_m24c04::ready: polls the EEPROM for ACK (bounded). */
bool n2k_hal2_eeprom_ready(void *, uint8_t);
#endif
