/**
 * @file n2k_stm32_hal2.c
 * @brief STM32C5 HAL2 CAN/EEPROM adapter (see n2k_stm32_hal2.h).
 */
#include "n2k_stm32_hal2.h"
#include <string.h>
bool n2k_hal2_tx_pending(void *ctx) {
    /* One buffer at a time: with HAL_FDCAN_TX_BUFFER_ALL, HAL2 2.1.0 tests (TXBRP & ALL) == ALL. */
    static const uint32_t buffers[]={HAL_FDCAN_TX_BUFFER_0,HAL_FDCAN_TX_BUFFER_1,HAL_FDCAN_TX_BUFFER_2};
    for(unsigned i=0;i<sizeof buffers/sizeof *buffers;i++)
        if(HAL_FDCAN_GetTxBufferMessageStatus(ctx,buffers[i])==HAL_FDCAN_TX_BUFFER_PENDING) return true;
    return false;
}
bool n2k_hal2_cancel(void *ctx) {
    if(!n2k_hal2_tx_pending(ctx)) return true;
    (void)HAL_FDCAN_ReqAbortOfTxBuffer(ctx,HAL_FDCAN_TX_BUFFER_ALL);
    return false;
}
bool n2k_hal2_send(void *ctx, const n2k_frame *f) {
    if(!ctx || f->dlc>8 || f->id>0x1FFFFFFFu) return false;
    hal_fdcan_tx_header_t h={0};
    h.b.identifier=f->id; h.b.identifier_type=HAL_FDCAN_ID_EXTENDED;
    h.b.data_length=(hal_fdcan_data_length_code_t)f->dlc;
    /* Zero header fields select data frame, classic CAN, no BRS, no TX event. */
    return HAL_FDCAN_ReqTransmitMsgFromFIFOQ(ctx,&h,f->data)==HAL_OK;
}
bool n2k_hal2_receive(hal_fdcan_handle_t *can, n2k_frame *f) {
    hal_fdcan_rx_header_t h; uint8_t data[64];
    /* Bound ISR work even when unrelated traffic is present. */
    for(unsigned i=0;i<8;i++) {
        if(HAL_FDCAN_GetReceivedMessage(can,HAL_FDCAN_RX_FIFO_0,&h,data)!=HAL_OK) return false;
        if(h.b.identifier_type!=HAL_FDCAN_ID_EXTENDED || h.b.frame_type!=0 ||
           h.b.frame_format!=0 || h.b.data_length>8) continue;
        f->id=h.b.identifier; f->dlc=(uint8_t)h.b.data_length; memcpy(f->data,data,f->dlc); return true;
    }
    return false;
}
bool n2k_hal2_eeprom_read(void *ctx, uint8_t device, uint8_t mem, uint8_t *p, size_t len) {
    return HAL_I2C_MASTER_MemRead(ctx,(uint32_t)device<<1,mem,HAL_I2C_MEM_ADDR_8BIT,p,(uint32_t)len,20)==HAL_OK;
}
bool n2k_hal2_eeprom_write(void *ctx, uint8_t device, uint8_t mem, const uint8_t *p, size_t len) {
    return HAL_I2C_MASTER_MemWrite(ctx,(uint32_t)device<<1,mem,HAL_I2C_MEM_ADDR_8BIT,p,(uint32_t)len,20)==HAL_OK;
}
bool n2k_hal2_eeprom_ready(void *ctx, uint8_t device) {
    /* HAL2 PollForSlaveReady makes a single attempt and fails on the first NACK; the EEPROM
       NACKs during its write cycle (M24C04 tW max 5 ms), so retry for up to 20 ms. */
    uint32_t start=HAL_GetTick();
    for(;;) {
        if(HAL_I2C_MASTER_PollForSlaveReady(ctx,(uint32_t)device<<1,5)==HAL_OK) return true;
        if(HAL_GetTick()-start>=20u) return false;
    }
}
