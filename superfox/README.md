The decoder for SuperFox (`sfrx`) and its test transmitter (`sfoxsim`) from WSJT-X, only the files they need, unchanged:
https://github.com/WSJTX/wsjtx, commit 967c85a6119110788b0df3782cf796485b2cee14.

Copyright (C) 2001-2026 Joe Taylor K1JT, Steve Franke K9AN, Nico Palermo IV3NWV and the WSJT Development Group, GNU General
Public License version 3 or later. The full text is in `../LICENSE`.

New are `crc14.c`, which replaces a library, and `build.sh`. Here only received signals are decoded.
