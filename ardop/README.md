# ARDOP

The modem for Winlink with ARDOP is **ardopcf** 1.0.4.1.3 by Rick Muething KN6KB, John Wiseman G8BPQ and Peter LaRue AI7YN, MIT licence, from https://github.com/pflarue/ardop. Its author has ended the development, so the source lies here: the folders `src/common`, `src/linux`, `webgui` and the needed ones of `lib`, unchanged.

`build.sh <folder>` builds it. One thing is changed: the modem only listens on this computer. As it comes, everybody in the network could connect to it. Compilers from gcc 14 on refuse some old lines in the part for USB-HID, which EasyRIG does not use; `build.sh` tells them to go on.

EasyRIG starts the program for a connection and ends it afterwards, see `easyrig/ardop.py`.
