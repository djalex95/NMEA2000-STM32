/**
 * @file n2k.h
 * @brief Portable NMEA 2000 node: address claim, fast packet, product information,
 *        binary switch / load control (127500..127502), group function and
 *        addressed proprietary PGNs.
 *
 * The node is plain C without dynamic memory or OS dependency. The owner task
 * feeds received frames (n2k_receive), calls n2k_poll periodically and sends
 * through the n2k_callbacks::send callback. All functions must be called from
 * one owner context; none is ISR-safe.
 */
#ifndef N2K_H
#define N2K_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

/** @brief Maximum payload of a fast-packet message in bytes. */
#define N2K_MAX_DATA 223u
/** @brief Maximum number of switch/load channels per node. */
#define N2K_CHANNELS 28u
/** @brief Size of the transmit frame queue. */
#define N2K_TX_FRAMES 128u
/** @brief Concurrent fast-packet / BAM reassembly sessions. */
#define N2K_RX_SESSIONS 8u
/** @brief Global (broadcast) destination address. */
#define N2K_GLOBAL 255u
/** @brief Null address (cannot claim). */
#define N2K_NULL 254u
/** @brief Highest claimable source address. */
#define N2K_MAX_ADDRESS 251u
/** @name PGNs handled by the node
 *  @{ */
#define N2K_PGN_ACK 59392u
#define N2K_PGN_REQUEST 59904u
#define N2K_PGN_TP_DT 60160u
#define N2K_PGN_TP_CM 60416u
#define N2K_PGN_PROPRIETARY_A 61184u
#define N2K_PGN_CLAIM 60928u
#define N2K_PGN_COMMANDED_ADDRESS 65240u
#define N2K_PGN_MEASUREMENT 65280u
#define N2K_PGN_GROUP 126208u
#define N2K_PGN_LIST 126464u
#define N2K_PGN_HEARTBEAT 126993u
#define N2K_PGN_PRODUCT 126996u
#define N2K_PGN_CONFIG 126998u
#define N2K_PGN_LOAD 127500u
#define N2K_PGN_SWITCH_STATUS 127501u
#define N2K_PGN_SWITCH_CONTROL 127502u
#define N2K_PGN_PROPRIETARY_FAST 126720u

/** @} */

/** @brief One classic CAN frame: 29-bit extended id, length, data. */
typedef struct { uint32_t id; uint8_t dlc; uint8_t data[8]; } n2k_frame;
/** @brief A complete (reassembled) message with PGN, addresses and payload. */
typedef struct {
    uint32_t pgn;
    uint8_t src, dst, priority;
    uint16_t len;
    uint8_t data[N2K_MAX_DATA];
} n2k_message;
/** @brief Sends one frame. Return true only when the hardware/driver accepted ownership of the frame.
 * Queue implementations must preserve order. No callback may re-enter the node. */
typedef bool (*n2k_send_fn)(void *, const n2k_frame *);
/** @brief Switches a channel in hardware; false if the hardware refused (counted in stats). */
typedef bool (*n2k_output_fn)(void *, uint8_t channel, bool on, uint8_t duty);
/** @brief Receives messages the node does not handle itself (e.g. proprietary PGNs). */
typedef void (*n2k_message_fn)(void *, const n2k_message *);
/** @brief Callbacks of a node; context is passed as first argument to each. */
typedef struct {
    void *context;
    n2k_send_fn send;
    n2k_output_fn output;
    n2k_message_fn message;
    /* Abort old hardware TX frames; true only once no old frame is pending.
     * Required for asynchronous hardware TX; NULL only for synchronous buses. */
    bool (*cancel_tx)(void *);
} n2k_callbacks;

/** @brief Runtime settings, encoded explicitly for storage (never persist a C struct).
 * unique number/manufacturer belong to the immutable provisioning identity. */
typedef struct {
    uint8_t address, device_instance, system_instance, bank_instance;
    char description1[65], description2[65];
} n2k_settings;
/** @brief Immutable identity of the device (NAME fields, product information, channels). */
typedef struct {
    uint32_t unique_number; /* 21 bits: provision uniquely within manufacturer */
    uint16_t manufacturer, product_code;
    /* channels==0: protocol-only node (e.g. a bootloader) without 127500/127501/127502. */
    uint8_t device_class, device_function, industry, channels;
    uint32_t dimmable_mask;
    uint32_t heartbeat_ms, report_ms;
    /* 126996 Load Equivalency Number: bus current in 50 mA steps, 1 for a node
     * not powered from the bus. 0 = not set, sent as 255 (not available). */
    uint8_t load_equivalency;
    char model[32], software[32], model_version[32], serial[32];
    /* The application handles addressed proprietary PGNs 61184 (single frame) and
     * 126720 (fast packet, always reassembled) in the message callback. When true,
     * both are advertised in the 126464 PGN lists. */
    bool proprietary;
} n2k_identity;
/** @brief Address claim state (READY: address owned, application traffic allowed). */
typedef enum { N2K_CLAIM_PENDING, N2K_CLAIM_WAIT, N2K_READY,
               N2K_CANNOT_CLAIM, N2K_DUPLICATE_NAME } n2k_state;
/** @brief Internal fast-packet / BAM reassembly session. */
typedef struct {
    bool active;
    uint32_t pgn, time;
    uint8_t src, dst, sequence, next, priority;
    uint16_t expected, used;
    uint8_t data[N2K_MAX_DATA];
} n2k_reassembly;
/** @brief Error counters of a node (never reset by the library). */
typedef struct {
    uint32_t malformed, rx_timeouts, tx_full, conflicts, output_errors;
} n2k_statistics;
/** @brief Node state; treat as opaque, use the functions below. */
typedef struct {
    n2k_identity identity;
    n2k_settings settings;
    n2k_callbacks callbacks;
    uint64_t name;
    n2k_state state;
    uint8_t address, sequence, heartbeat_sequence;
    bool claim_sent, settings_dirty, cancel_pending, switch_pending;
    uint32_t now, claim_time, heartbeat_time, report_time, revision;
    uint8_t occupied[32];
    n2k_frame tx[N2K_TX_FRAMES];
    uint16_t tx_head, tx_count;
    n2k_reassembly rx[N2K_RX_SESSIONS], bam[N2K_RX_SESSIONS];
    bool on[N2K_CHANNELS];
    uint8_t duty[N2K_CHANNELS];
    uint32_t reports_pending, measurements_pending;
    uint16_t milliamps[N2K_CHANNELS], centivolts[N2K_CHANNELS];
    uint32_t blocked_at;
    bool tx_blocked;
    uint32_t fault_mask; /* channels reported as Error (2) in 127501 */
    /* Instance change by 126208 Command on 60928: applied after its ACK has been sent. */
    bool instance_pending;
    uint32_t instance_time;
    uint8_t instance_device, instance_system;
    n2k_statistics stats;
} n2k_node;

/** @brief Builds a 29-bit CAN id; for PDU1 PGNs @p dst goes into the PS field. */
uint32_t n2k_can_id(uint32_t pgn, uint8_t priority, uint8_t src, uint8_t dst);
/** @brief Fills pgn, src, dst and priority of @p message from a CAN id (dst = N2K_GLOBAL for PDU2). */
void n2k_decode_id(uint32_t id, n2k_message *message);
/** @brief Computes the 64-bit NAME from identity and instance settings. */
uint64_t n2k_name(const n2k_identity *, const n2k_settings *);
/** @brief True if address, system instance and description strings are in range. */
bool n2k_settings_valid(const n2k_settings *);
/**
 * @brief Initialises a node and starts claiming the address from @p settings.
 * @return false for invalid identity, settings or a missing send callback.
 */
bool n2k_init(n2k_node *, const n2k_identity *, const n2k_settings *,
              const n2k_callbacks *, uint32_t now_ms);
/* All node operations are single-owner task/main-loop functions, NOT ISR-safe. */
/** @brief Processes one received CAN frame (filters, reassembles, answers, dispatches). */
void n2k_receive(n2k_node *, const n2k_frame *, uint32_t now_ms);
/**
 * @brief Periodic work: address claim timing, heartbeat, load/switch reports and
 *        draining the transmit queue through n2k_callbacks::send.
 */
void n2k_poll(n2k_node *, uint32_t now_ms);
/**
 * @brief Queues an application message; fast-packet PGNs are split automatically.
 * @return false if the node is not READY, the message is invalid or the queue is full.
 */
bool n2k_send(n2k_node *, const n2k_message *);
/** @brief Claims a new source address (restarts the address claim). */
bool n2k_set_address(n2k_node *, uint8_t);
/**
 * @brief Applies new settings (instances, descriptions, address).
 *
 * Marks the settings dirty for persistence; a changed address or NAME restarts
 * the address claim.
 */
bool n2k_configure(n2k_node *, const n2k_settings *);
/** @brief Switches a channel through n2k_callbacks::output and reports the new state. */
bool n2k_set_output(n2k_node *, uint8_t channel, bool on, uint8_t duty);
/** @brief Publishes observed hardware state without invoking the output callback. */
bool n2k_observe_output(n2k_node *, uint8_t channel, bool on, uint8_t duty);
/**
 * @brief Marks a channel as faulted (or clears it).
 *
 * A faulted channel is reported as Error (2) in 127501 instead of Off/On; a change
 * sends 127501 at once. 127500 is not affected. The fault itself (latching, reset)
 * belongs to the application.
 * @return false for an invalid channel.
 */
bool n2k_observe_fault(n2k_node *, uint8_t channel, bool fault);
/** @brief Drops stale protocol traffic and reclaims the address after a transport restart (e.g. bus-off). */
void n2k_restart_claim(n2k_node *);
/** @brief Schedules PGN 65280. Only the latest unsent mA and 10 mV sample per channel is kept. */
bool n2k_send_measurement(n2k_node *, uint8_t channel, uint16_t milliamps,
                         uint16_t centivolts);
/** @brief Confirms that settings with @p revision were stored; clears the dirty flag if still current. */
void n2k_settings_saved(n2k_node *, uint32_t revision);
#ifdef __cplusplus
}
#endif
#endif
