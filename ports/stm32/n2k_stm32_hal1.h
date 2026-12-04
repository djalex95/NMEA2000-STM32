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
bool n2k_hal1_send(void *, const n2k_frame *);
bool n2k_hal1_cancel(void *);
bool n2k_hal1_receive(void *, n2k_frame *);
#endif
