#ifndef N2K_H
#define N2K_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

#define N2K_MAX_DATA 223u
#define N2K_CHANNELS 28u
#define N2K_TX_FRAMES 128u
#define N2K_RX_SESSIONS 8u
#define N2K_GLOBAL 255u
#define N2K_NULL 254u
#define N2K_MAX_ADDRESS 251u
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

typedef struct { uint32_t id; uint8_t dlc; uint8_t data[8]; } n2k_frame;
typedef struct {
    uint32_t pgn;
    uint8_t src, dst, priority;
    uint16_t len;
    uint8_t data[N2K_MAX_DATA];
} n2k_message;
/* Return true only when the hardware/driver accepted ownership of the frame.
 * Queue implementations must preserve order. No callback may re-enter the node. */
typedef bool (*n2k_send_fn)(void *, const n2k_frame *);
typedef bool (*n2k_output_fn)(void *, uint8_t channel, bool on, uint8_t duty);
typedef void (*n2k_message_fn)(void *, const n2k_message *);
typedef struct {
    void *context;
    n2k_send_fn send;
    n2k_output_fn output;
    n2k_message_fn message;
    /* Abort old hardware TX frames; true only once no old frame is pending.
     * Required for asynchronous hardware TX; NULL only for synchronous buses. */
    bool (*cancel_tx)(void *);
} n2k_callbacks;

/* Runtime settings, encoded explicitly for storage (never persist a C struct).
 * unique number/manufacturer belong to the immutable provisioning identity. */
typedef struct {
    uint8_t address, device_instance, system_instance, bank_instance;
    char description1[65], description2[65];
} n2k_settings;
typedef struct {
    uint32_t unique_number; /* 21 bits: provision uniquely within manufacturer */
    uint16_t manufacturer, product_code;
    /* channels==0: protocol-only node (e.g. a bootloader) without 127500/127501/127502. */
    uint8_t device_class, device_function, industry, channels;
    uint32_t dimmable_mask;
    uint32_t heartbeat_ms, report_ms;
    char model[32], software[32], model_version[32], serial[32];
    /* The application handles addressed proprietary PGNs 61184 (single frame) and
     * 126720 (fast packet, always reassembled) in the message callback. When true,
     * both are advertised in the 126464 PGN lists. */
    bool proprietary;
} n2k_identity;
typedef enum { N2K_CLAIM_PENDING, N2K_CLAIM_WAIT, N2K_READY,
               N2K_CANNOT_CLAIM, N2K_DUPLICATE_NAME } n2k_state;
typedef struct {
    bool active;
    uint32_t pgn, time;
    uint8_t src, dst, sequence, next, priority;
    uint16_t expected, used;
    uint8_t data[N2K_MAX_DATA];
} n2k_reassembly;
typedef struct {
    uint32_t malformed, rx_timeouts, tx_full, conflicts, output_errors;
} n2k_statistics;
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
    uint32_t reports_pending;
    n2k_statistics stats;
} n2k_node;

uint32_t n2k_can_id(uint32_t pgn, uint8_t priority, uint8_t src, uint8_t dst);
void n2k_decode_id(uint32_t id, n2k_message *message);
uint64_t n2k_name(const n2k_identity *, const n2k_settings *);
bool n2k_settings_valid(const n2k_settings *);
bool n2k_init(n2k_node *, const n2k_identity *, const n2k_settings *,
              const n2k_callbacks *, uint32_t now_ms);
/* All node operations are single-owner task/main-loop functions, NOT ISR-safe. */
void n2k_receive(n2k_node *, const n2k_frame *, uint32_t now_ms);
void n2k_poll(n2k_node *, uint32_t now_ms);
bool n2k_send(n2k_node *, const n2k_message *);
bool n2k_set_address(n2k_node *, uint8_t);
bool n2k_configure(n2k_node *, const n2k_settings *);
bool n2k_set_output(n2k_node *, uint8_t channel, bool on, uint8_t duty);
/* Publish observed hardware state without invoking the output callback. */
bool n2k_observe_output(n2k_node *, uint8_t channel, bool on, uint8_t duty);
/* Drop stale protocol traffic and reclaim after a transport restart. */
void n2k_restart_claim(n2k_node *);
bool n2k_send_measurement(n2k_node *, uint8_t channel, uint16_t milliamps,
                         uint16_t centivolts);
void n2k_settings_saved(n2k_node *, uint32_t revision);
#ifdef __cplusplus
}
#endif
#endif
