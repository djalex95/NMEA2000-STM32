/* Integration example for BOTH C552RET6 (dimmer) and C552CET6 (relay).
 * Board firmware calls example_start after HAL init, before scheduler/IRQ.
 * It supplies the actual channel count, unique provisioned number and output
 * callback. No GPIO assignments or assumed EEPROM address straps are hidden. */
#include "n2k_stm32_hal2.h"
#include "n2k_freertos.h"
#include <string.h>

static n2k_node node;
static n2k_freertos runtime;
static n2k_m24c04 eeprom;
static StaticTask_t protocol_tcb, storage_tcb;
static StackType_t protocol_stack[1536], storage_stack[512];
static struct {
    hal_fdcan_handle_t *can;
    n2k_output_fn apply;
    void *outputs;
} board;
static bool send(void *ctx, const n2k_frame *f) { (void)ctx; return n2k_hal2_send(board.can,f); }
static bool cancel(void *ctx) { (void)ctx; return n2k_hal2_cancel(board.can); }
static bool apply(void *ctx, uint8_t ch, bool on, uint8_t duty) {
    (void)ctx; return board.apply(board.outputs,ch,on,duty);
}
bool example_start(hal_fdcan_handle_t *can, hal_i2c_handle_t *i2c,
                   uint8_t eeprom_address, const n2k_identity *identity,
                   const n2k_settings *defaults, n2k_output_fn outputs, void *output_context) {
    if(!can || !i2c || !identity || !defaults || !outputs) return false;
    board.can=can; board.apply=outputs; board.outputs=output_context;
    eeprom=(n2k_m24c04){i2c,eeprom_address,n2k_hal2_eeprom_read,n2k_hal2_eeprom_write,n2k_hal2_eeprom_ready};
    n2k_storage storage=n2k_m24c04_storage(&eeprom);
    n2k_settings settings=*defaults;
    n2k_store_result result=n2k_store_load(&storage,&settings);
    if(result==N2K_STORE_IO_ERROR) return false; /* Do not overwrite an unreadable EEPROM. */
    n2k_callbacks cb={NULL,send,apply,NULL,cancel};
    if(!n2k_init(&node,identity,&settings,&cb,HAL_GetTick())) return false;
    /* Boot policy belongs to the board. This example starts every output OFF. */
    for(uint8_t ch=0;ch<identity->channels;ch++) if(!outputs(output_context,ch,false,100)) return false;
    if(!n2k_freertos_init(&runtime,&node,&storage,HAL_GetTick)) return false;
    if(HAL_FDCAN_Start(can)!=HAL_OK) return false;
    TaskHandle_t protocol=xTaskCreateStatic(n2k_freertos_task,"n2k",1536,&runtime,
                                            tskIDLE_PRIORITY+3,protocol_stack,&protocol_tcb);
    TaskHandle_t store=xTaskCreateStatic(n2k_freertos_storage_task,"n2k-store",512,&runtime,
                                         tskIDLE_PRIORITY+1,storage_stack,&storage_tcb);
    return protocol && store;
}
/* Call from your FDCAN FIFO0 callback, after runtime initialization. IRQ
 * priority must allow FreeRTOS FromISR calls. Enable FIFO0 notifications in
 * board code. The function does not install or replace HAL callbacks. */
void example_rx_irq(void) {
    BaseType_t woken=pdFALSE; n2k_frame f;
    for(unsigned i=0;i<32 && n2k_hal2_receive(board.can,&f);i++)
        (void)n2k_freertos_rx_isr(&runtime,&f,&woken);
    portYIELD_FROM_ISR(woken);
}
bool example_change_address(uint8_t address) {
    if(address>N2K_MAX_ADDRESS) return false;
    n2k_rt_command command={0}; command.kind=N2K_RT_ADDRESS; command.value.address=address;
    return n2k_freertos_submit(&runtime,&command,0);
}
/* Example identity construction. Manufacturer and unique number MUST be
 * provisioned by the caller; a truncated UID hash cannot guarantee uniqueness.
 * Relay: dimmable_mask=0. Dimmer: one bit per PWM-capable channel. */
bool example_identity(n2k_identity *i, uint16_t manufacturer, uint32_t unique,
                      uint8_t channels, bool relay) {
    if(!i || channels==0 || channels>N2K_CHANNELS) return false;
    memset(i,0,sizeof *i); i->manufacturer=manufacturer; i->unique_number=unique;
    i->device_class=30; i->device_function=140; i->industry=4;
    i->channels=channels; i->dimmable_mask=relay ? 0 : (1u<<channels)-1;
    i->heartbeat_ms=60000; i->report_ms=4000; i->product_code=relay ? 2 : 1;
    strcpy(i->model,relay ? "Relay Card" : "LED Dimmer"); strcpy(i->software,"0.1.0");
    strcpy(i->model_version,relay ? "STM32C552CET6" : "STM32C552RET6");
    return true;
}
