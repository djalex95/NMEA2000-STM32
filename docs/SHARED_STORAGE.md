# Shared storage integration

Added 2026-12-05. The portable core can use an application-owned storage service.
`n2k_persistence.h` exports schema 1 (134 bytes): address/instances and two bounded
65-byte strings. It contains no HAL, RTOS, medium, addresses, CRC envelope or slots.
Decode validates length, schema and settings before modifying its destination.
The application owns the durable envelope and migration.

1. Load and decode settings before n2k_init/address claiming. Distinguish missing,
   corrupt, unsupported and I/O-error results. Do not silently erase on I/O error.
2. In the single node-owner context call n2k_persist_snapshot when settings are dirty.
   It refuses snapshots before N2K_READY and returns a copied payload and revision.
3. Enqueue that copied payload in the application storage service, using a logical key.
   Queue acceptance is not a durable commit. Decide the save delay in the application.
4. On verified commit, deliver the completion back to the node owner and call
   n2k_settings_saved(node, captured_revision). Stale revisions cannot clear new changes.
5. Retry failed commits with bounded load; the storage worker must not mutate the node.

A typical application implements storage_n2k_load/submit/poll as the bridge
to its single EEPROM task and shared record. Its CAN task owns the node and calls these adapters. No pointer to node or temporary stack payload is queued to the writer.

The existing n2k_storage and n2k_freertos_storage_task APIs remain **legacy standalone**
options. In shared mode do not instantiate that worker or run its fixed EEPROM
format. Existing examples have not all been converted. Integrate the portable node
in your own owner task with the new adapter; the legacy FreeRTOS initializer still
expects its original standalone storage API.

Existing records use the same schema-1 payload; the application may validate and
migrate the old envelope. An application can store NMEA settings and its own state
(e.g. channel states) in two shared atomic records, preserving each client's separately scheduled snapshot.
Codec/ownership tests for the shared mode are not yet part of this repository;
existing library/Cerbo regression tests remain passing. No hardware validation yet.
