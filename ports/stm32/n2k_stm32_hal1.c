/**
 * @file n2k_stm32_hal1.c
 * @brief Classic STM32 HAL CAN adapter (see n2k_stm32_hal1.h).
 */
#include "n2k_stm32_hal1.h"
#include <string.h>
#ifdef N2K_HAL1_FDCAN
/* HAL1 families/releases differ: some DLC constants are shifted, others not. */
static const uint32_t dlc_code[9]={FDCAN_DLC_BYTES_0,FDCAN_DLC_BYTES_1,FDCAN_DLC_BYTES_2,
    FDCAN_DLC_BYTES_3,FDCAN_DLC_BYTES_4,FDCAN_DLC_BYTES_5,FDCAN_DLC_BYTES_6,
    FDCAN_DLC_BYTES_7,FDCAN_DLC_BYTES_8};
#endif
bool n2k_hal1_cancel(void *ctx) {
#ifdef N2K_HAL1_BXCAN
    uint32_t all=CAN_TX_MAILBOX0|CAN_TX_MAILBOX1|CAN_TX_MAILBOX2;
    if(!HAL_CAN_IsTxMessagePending(ctx,all)) return true;
    (void)HAL_CAN_AbortTxRequest(ctx,all);
#else
#ifdef FDCAN_TX_BUFFER31
    uint32_t all=0xFFFFFFFFu;
#else
    uint32_t all=FDCAN_TX_BUFFER0|FDCAN_TX_BUFFER1|FDCAN_TX_BUFFER2;
#endif
    if(!HAL_FDCAN_IsTxBufferMessagePending(ctx,all)) return true;
    (void)HAL_FDCAN_AbortTxRequest(ctx,all);
#endif
    return false;
}
bool n2k_hal1_send(void *ctx, const n2k_frame *f) {
    if(!ctx || f->dlc>8 || f->id>0x1FFFFFFFu) return false;
#ifdef N2K_HAL1_BXCAN
    CAN_TxHeaderTypeDef h={0}; uint32_t mailbox;
    h.ExtId=f->id; h.IDE=CAN_ID_EXT; h.RTR=CAN_RTR_DATA; h.DLC=f->dlc;
    /* Legacy HAL signature is non-const, but does not mutate TX payload. */
    uint8_t data[8]; memcpy(data,f->data,8);
    return HAL_CAN_AddTxMessage(ctx,&h,data,&mailbox)==HAL_OK;
#else
    FDCAN_TxHeaderTypeDef h={0};
    h.Identifier=f->id; h.IdType=FDCAN_EXTENDED_ID; h.TxFrameType=FDCAN_DATA_FRAME;
    h.DataLength=dlc_code[f->dlc]; h.FDFormat=FDCAN_CLASSIC_CAN;
    h.BitRateSwitch=FDCAN_BRS_OFF; h.ErrorStateIndicator=FDCAN_ESI_ACTIVE;
    h.TxEventFifoControl=FDCAN_NO_TX_EVENTS;
    uint8_t data[8]; memcpy(data,f->data,8);
    return HAL_FDCAN_AddMessageToTxFifoQ(ctx,&h,data)==HAL_OK;
#endif
}
bool n2k_hal1_receive(void *ctx, n2k_frame *f) {
    for(unsigned i=0;i<8;i++) {
#ifdef N2K_HAL1_BXCAN
        CAN_RxHeaderTypeDef h; uint8_t data[8];
        if(HAL_CAN_GetRxMessage(ctx,CAN_RX_FIFO0,&h,data)!=HAL_OK) return false;
        if(h.IDE!=CAN_ID_EXT || h.RTR!=CAN_RTR_DATA || h.DLC>8) continue;
        f->id=h.ExtId; f->dlc=(uint8_t)h.DLC;
#else
        FDCAN_RxHeaderTypeDef h; uint8_t data[64];
        if(HAL_FDCAN_GetRxMessage(ctx,FDCAN_RX_FIFO0,&h,data)!=HAL_OK) return false;
        if(h.IdType!=FDCAN_EXTENDED_ID || h.RxFrameType!=FDCAN_DATA_FRAME ||
           h.FDFormat!=FDCAN_CLASSIC_CAN) continue;
        unsigned dlc=0; while(dlc<9 && dlc_code[dlc]!=h.DataLength) ++dlc;
        if(dlc>8) continue;
        f->id=h.Identifier; f->dlc=(uint8_t)dlc;
#endif
        memcpy(f->data,data,f->dlc); return true;
    }
    return false;
}
