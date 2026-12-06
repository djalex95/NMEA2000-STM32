/**
 * @file n2k_freertos.c
 * @brief FreeRTOS runtime (see n2k_freertos.h).
 */
#include "n2k_freertos.h"
#include <string.h>
bool n2k_freertos_init(n2k_freertos *r, n2k_node *n, const n2k_storage *s, uint32_t (*ms)(void)) {
    if(!r || !n || !s || !s->read || !s->write || !ms) return false;
    memset(r,0,sizeof *r); r->node=n; r->storage=*s; r->millis=ms;
    r->rx=xQueueCreateStatic(N2K_RT_RX_DEPTH,sizeof(n2k_frame),r->rx_memory,&r->rx_control);
    r->commands=xQueueCreateStatic(8,sizeof(n2k_rt_command),r->commands_memory,&r->commands_control);
    r->snapshots=xQueueCreateStatic(1,sizeof(n2k_rt_snapshot),r->snapshots_memory,&r->snapshots_control);
    r->saved=xQueueCreateStatic(1,sizeof(uint32_t),r->saved_memory,&r->saved_control);
    return r->rx && r->commands && r->snapshots && r->saved;
}
bool n2k_freertos_rx_isr(n2k_freertos *r, const n2k_frame *f, BaseType_t *woken) {
    if(xQueueSendFromISR(r->rx,f,woken)==pdPASS) return true;
    ++r->rx_dropped; return false;
}
bool n2k_freertos_submit(n2k_freertos *r, const n2k_rt_command *cmd, TickType_t wait) {
    return xQueueSend(r->commands,cmd,wait)==pdPASS;
}
void n2k_freertos_task(void *arg) {
    n2k_freertos *r=arg; uint32_t saved, snapshot_time=r->millis();
    for(;;) {
        n2k_frame f;
        /* Bound work so sustained input cannot starve claiming, TX or commands. */
        for(unsigned i=0;i<32 && xQueueReceive(r->rx,&f,0)==pdPASS;i++)
            n2k_receive(r->node,&f,r->millis());
        n2k_rt_command cmd;
        for(unsigned i=0;i<8 && xQueueReceive(r->commands,&cmd,0)==pdPASS;i++) {
            switch(cmd.kind) {
            case N2K_RT_OUTPUT: (void)n2k_set_output(r->node,cmd.value.output.channel,
                                    cmd.value.output.on,cmd.value.output.duty); break;
            case N2K_RT_CONFIG: (void)n2k_configure(r->node,&cmd.value.config); break;
            case N2K_RT_ADDRESS: (void)n2k_set_address(r->node,cmd.value.address); break;
            case N2K_RT_FRAME: n2k_receive(r->node,&cmd.value.frame,r->millis()); break;
            }
        }
        if(xQueueReceive(r->saved,&saved,0)==pdPASS) n2k_settings_saved(r->node,saved);
        uint32_t now=r->millis(); n2k_poll(r->node,now);
        if(r->node->state==N2K_READY && r->node->settings_dirty && (uint32_t)(now-snapshot_time)>=1000) {
            n2k_rt_snapshot snapshot={r->node->settings,r->node->revision};
            (void)xQueueOverwrite(r->snapshots,&snapshot); snapshot_time=now;
        }
        /* One tick; use >=1kHz for the documented RX budget at full CAN load. */
        vTaskDelay(1);
    }
}
void n2k_freertos_storage_task(void *arg) {
    n2k_freertos *r=arg; n2k_rt_snapshot snapshot;
    for(;;) if(xQueueReceive(r->snapshots,&snapshot,portMAX_DELAY)==pdPASS) {
        if(n2k_store_save(&r->storage,&snapshot.settings))
            (void)xQueueOverwrite(r->saved,&snapshot.revision);
        else ++r->storage_errors; /* protocol task retries the still-dirty revision */
    }
}
