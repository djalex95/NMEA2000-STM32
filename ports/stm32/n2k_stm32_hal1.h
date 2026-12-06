/**
 * @file n2k_stm32_hal1.h
 * @brief CAN adapter for STM32 families with the classic HAL (bxCAN or FDCAN).
 */
#ifndef N2K_STM32_HAL1_H
#define N2K_STM32_HAL1_H
#include "n2k.h"
/* Define N2K_HAL_HEADER to your family header, e.g. "stm32f7xx_hal.h".
 * Define exactly one of N2K_HAL1_BXCAN or N2K_HAL1_FDCAN. */
#ifndef N2K_HAL_HEADER
#error Define N2K_HAL_HEADER to the STM32 family HAL header
#endif
#include N2K_HAL_HEADER
#if defined(N2K_HAL1_BXCAN) == defined(N2K_HAL1_FDCAN)
#error Select exactly one CAN peripheral
#endif
/** @brief n2k_callbacks::send: puts one frame into a free TX mailbox/FIFO slot. */
bool n2k_hal1_send(void *, const n2k_frame *);
/** @brief n2k_callbacks::cancel_tx: aborts pending TX; true once nothing is pending. */
bool n2k_hal1_cancel(void *);
/** @brief Pulls one extended data frame from RX FIFO 0; false if none. */
bool n2k_hal1_receive(void *, n2k_frame *);
#endif
