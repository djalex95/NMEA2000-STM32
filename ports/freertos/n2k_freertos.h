/**
 * @file n2k_freertos.h
 * @brief FreeRTOS runtime for a node: RX queue from the CAN ISR, command queue,
 *        node task and storage worker task (static allocation only).
 */
#ifndef N2K_FREERTOS_H
#define N2K_FREERTOS_H
#include "n2k_storage.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
/** @brief Depth of the receive frame queue. */
#define N2K_RT_RX_DEPTH 128
/** @brief Kind of a command for the node task. */
typedef enum { N2K_RT_FRAME, N2K_RT_OUTPUT, N2K_RT_CONFIG, N2K_RT_ADDRESS } n2k_rt_kind;
/** @brief Command for the node task (frame, output, configuration or address). */
typedef struct {
    n2k_rt_kind kind;
    union {
        n2k_frame frame;
        struct { uint8_t channel, duty; bool on; } output;
        n2k_settings config;
        uint8_t address;
    } value;
} n2k_rt_command;
/** @brief Settings snapshot handed to the storage worker. */
typedef struct { n2k_settings settings; uint32_t revision; } n2k_rt_snapshot;
/** @brief Runtime state; initialise with n2k_freertos_init. */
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
/** @brief Initialize before starting tasks/enabling the receive IRQ. settings must
 * already be loaded through n2k_store_load before n2k_init. Static allocation
 * must be enabled in FreeRTOSConfig.h. */
bool n2k_freertos_init(n2k_freertos *, n2k_node *, const n2k_storage *, uint32_t (*)(void));
/** @brief Queues a received frame from the CAN RX ISR (drops and counts when full). */
bool n2k_freertos_rx_isr(n2k_freertos *, const n2k_frame *, BaseType_t *woken);
/** @brief Sends a command to the node task, waiting up to @p wait ticks. */
bool n2k_freertos_submit(n2k_freertos *, const n2k_rt_command *, TickType_t wait);
/** @brief Node task (argument: n2k_freertos *): receives, executes commands, polls the node. */
void n2k_freertos_task(void *);
/** @brief Storage worker task (argument: n2k_freertos *): saves settings snapshots. */
void n2k_freertos_storage_task(void *);
#endif
