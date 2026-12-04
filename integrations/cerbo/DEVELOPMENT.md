# Joint development with NMEA2000-STM32

This directory is an evolving copy of the user's Cerbo prototype. The original
README/INSTALL describe that prototype and do not establish compatibility with
every Venus OS/GUIv2 release. Test on the intended Cerbo before installation.
No live Cerbo was modified as part of this initial implementation.

When using the installer, copy this directory as `/data/dbus-n2k-dimmer` on
the GX (not `/data/cerbo`). For example, from the repository root:

```sh
scp -r integrations/cerbo root@<gx-ip>:/data/dbus-n2k-dimmer
```

Do not install over an existing directory without reviewing/backing up its
`config`; the example above is for a new installation. Follow INSTALL.md for
the prototype's service setup and verify it on the target Venus OS version.

Changes in this baseline:

- `--relay-channel NAME_HEX:CHANNEL` declares actual relay hardware. It offers
  only the toggle UI type, rejects dimming/type-change requests and sends state
  commands without a PWM field. The NAME-based setting survives address changes.
  For mixed installations, repeat the flag per hardware relay channel.
- Fast Packet reassembly separates destination and sequence as well as PGN and
  source. Malformed lengths, short frames, excessive sessions, remote/error CAN
  frames and oversized DLC are rejected.
- CTest exercises the bridge codec and driver, and exchanges messages between
  the compiled C library and the actual Python codec.

Example service config (replace NAME and channel/interface):

```sh
EXTRA="--write-name --relay-channel C03C8C00FF400001:0"
```

The existing driver already keys discovered devices by NAME rather than CAN
address. It still needs live regression testing for service registration,
settings migration, offline behavior and mixed relay/dimmer installations.
ACK/error display and configuration UI beyond custom names remain development
work. Its own address persistence and complete protocol handling also need review;
the new STM32 EEPROM implementation does not automatically change the Linux node.

The draft `config` retains the supplied `CHANNEL=can8`. Choose your actual
SocketCAN interface before running the installer. Installer scripts are included
for continuity, but are not executed by the library build or tests.
