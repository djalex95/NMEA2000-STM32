# Initial protocol contract

This is the implemented development profile, not a claim to implement every
NMEA 2000 function. Broadcast application traffic is suppressed until claiming
completes. Outgoing frames use the node's current address, never a caller-supplied
source. Directed incoming traffic for another node is discarded.

| PGN | Direction | Implemented behavior |
| --- | --- | --- |
| 59392 | TX | Negative acknowledgement for unsupported directed ISO requests |
| 59904 | RX | ISO requests; address-claim requests are answered globally |
| 60928 | TX/RX | NAME arbitration, conflict/reclaim, cannot claim |
| 60416 / 60160 | RX | ISO-TP BAM for 9-byte Commanded Address only |
| 65240 | RX | Match full NAME, validate address 0..251, claim new address |
| 126208 | TX/RX | One-shot requests without selection, selected commands (127500, 126998, 60928 instances), ACK |
| 126464 | TX | Actual TX/RX PGN lists on request |
| 126993 | TX | Configured periodic heartbeat and request response |
| 126996 | TX | Product information on request |
| 126998 | TX/RX via 126208 | Two installation descriptions; manufacturer text is read-only |
| 127500 | TX / command target | Per-channel state and duty; initial/periodic/change reports |
| 127501 | TX | Binary switch-bank state (Off/On, Error for a faulted channel), on change and request |
| 127502 | RX | Binary switch-bank control for configured bank instance |
| 65280 | TX | Optional application-provided current and voltage |
| 61184 | TX/RX via callback | Addressed Proprietary A, single frame; handled by the application |
| 126720 | TX/RX via callback | Addressed proprietary fast packet, always reassembled; handled by the application |

61184/126720 appear in the 126464 lists only when `identity.proprietary` is set.
A node with `identity.channels == 0` is a protocol-only node (e.g. a bootloader):
it neither sends nor advertises 127500/127501/65280 and ignores 127502.

## Load controller commands

PGN 126208 Function Code 1, target PGN 127500; field/value pairs:

- Field 2: connection/channel ID (0..channels-1).
- Field 3: state 0=off, 2=on.
- Field 6: PWM duty 0..100.

One connection selector and at least one state/duty value are required. Duplicate
fields, invalid values and trailing/truncated bytes do not partially change an
output. A relay accepts state commands, rejects duty commands, and reports duty
as unavailable (255). The Cerbo bridge uses explicit relay-channel configuration;
it does not infer a capability from that unavailable value alone.

`n2k_set_output` uses the same validation for firmware commands. The output
callback returns true only after the hardware accepts the requested state. PWM
ramping/fading and protection trips belong to the device application.

## Configuration

PGN 126208 Function Code 1 targeting 126998 supports fields 1 and 2 as STRING_LAU
ASCII, each up to 64 bytes. Malformed strings and duplicate fields reject the
whole change. Empty descriptions are allowed. UTF-16 and arbitrary Group Function
read/write variants are not supported. Interval/priority changes are not silently
accepted. Unsupported functions receive an error rather than a success ACK.

Device and system instance can be set remotely with PGN 126208 Function Code 1
targeting 60928 (as MFDs and the GX device list do): field 3 device instance lower
(0..7), field 4 device instance upper (0..31), field 8 system instance (0..15), one
byte each. Other NAME fields are rejected (parameter error 1), values out of range
with error 3; nothing is applied then. The ACK is sent first; 50 ms after it left the
queue the node changes its NAME, claims its address again and marks the settings
dirty for persistence.

For address changes, use Commanded Address over global BAM or `n2k_set_address`.
An address command is not persisted until the new claim succeeds. The bank instance
is firmware-configurable through `n2k_configure` and persisted.

## Measurement message 65280

| Byte | Value |
| --- | --- |
| 0..1 | Manufacturer (11 bits), reserved=3 (2 bits), industry (3 bits), LE |
| 2 | Connection ID |
| 3..4 | Current in mA, uint16 LE, 65535 unavailable |
| 5..6 | Voltage in 10 mV, uint16 LE, 65535 unavailable |
| 7 | Reserved 255 |

The application supplies actual measurements. No simulation values are emitted
by the library. Manufacturer/industry must match the bridge configuration for
proprietary decoding. The draft bridge defaults to the prototype manufacturer
number 2042; it is not an allocation provided by this project.

## Deferred and integration-dependent behavior

- Lighting Zone 130561 and related Lighting PGNs require verified field layouts.
- General ISO-TP RTS/CTS and BAM beyond Commanded Address are not implemented.
- No full Group Function implementation (Read/Write fields, remote bank instance).
- Manufacturer provisioning, product LEN and certification metadata need board
  product configuration. Initial reports use unavailable values for the latter.
- Link recovery, random/backoff behavior under exceptional bus conditions and
  physical transmit-completion timing need hardware/conformance validation.
- Duplicate NAME is diagnosed rather than guessed away. No truncated UID hash
  can replace a unique-number allocation policy.

Fast Packet keys include source, destination, PGN and sequence; incomplete sessions
expire after 750 ms without progress. Maximum payload is 223 bytes. TX enqueue
reserves all frames of a message before writing any; hardware backpressure retains
queued frames. A new claim discards software TX and asks the port to abort old
hardware TX before sending a claim.
