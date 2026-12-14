# Cerbo GX driver: moved

The Venus OS driver `dbus-n2k-dimmer` (D-Bus bridge for the CAN LED Dimmer and
other nodes of this library) now lives in its own repository, with its full
history:

**https://github.com/djalex95/dbus-n2k-dimmer**

It is a SetupHelper-style package and is installed and updated with
[venuspkg](https://github.com/djalex95/venuspkg) or PackageManager.

The protocol codec shared with the driver stays here as `tools/n2k_can.py`
(used by `tools/n2k_check.py` and the interoperability test
`tests/test_interop.py`); its unit test is `tests/test_n2k_can.py`. The driver
repository carries a copy of `n2k_can.py`: change it there first and copy it
back here, so the interop test checks the codec the driver really uses.
