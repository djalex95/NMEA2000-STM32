#ifndef N2K_FREERTOS_H
#define N2K_FREERTOS_H
#include "n2k_storage.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#define N2K_RT_RX_DEPTH 128
typedef enum { N2K_RT_FRAME, N2K_RT_OUTPUT, N2K_RT_CONFIG, N2K_RT_ADDRESS } n2k_rt_kind;
typedef struct {
    n2k_rt_kind kind;
    union {
        n2k_frame frame;
        struct { uint8_t channel, duty; bool on; } output;
        n2k_settings config;
        uint8_t address;
    } value;
} n2k_rt_command;
typedef struct { n2k_settings settings; uint32_t revision; } n2k_rt_snapshot;
typedef struct {
    n2k_node *node;
    n2k_storage storage;
    uint32_t (*millis)(void);
    QueueHandle_t rx, commands, snapshots, saved;
    StaticQueue_t rx_control, commands_control, snapshots_control, saved_control;
    uint8_t rx_memory[N2K_RT_RX_DEPTH*sizeof(n2k_frame)];
    uint8_t commands_memory[8*sizeof(n2k_rt_command)];
    uint8_t snapshots_memory[sizeof(n2k_rt_snapshot)], saved_memory[sizeof(uint32_t)];
    uint32_t rx_dropped; /* updated only in serialized RX ISR */
    uint32_t storage_errors; /* updated only by storage worker */
} n2k_freertos;
/* Initialize before starting tasks/enabling the receive IRQ. settings must
 * already be loaded through n2k_store_load before n2k_init. Static allocation
 * must be enabled in FreeRTOSConfig.h. */
bool n2k_freertos_init(n2k_freertos *, n2k_node *, const n2k_storage *, uint32_t (*)(void));
bool n2k_freertos_rx_isr(n2k_freertos *, const n2k_frame *, BaseType_t *woken);
bool n2k_freertos_submit(n2k_freertos *, const n2k_rt_command *, TickType_t wait);
void n2k_freertos_task(void *);
void n2k_freertos_storage_task(void *);
#endif
