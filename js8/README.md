# JS8

`build.sh` fetches [JS8Call-improved](https://github.com/JS8Call-improved/JS8Call-improved) at a fixed version and builds its modem alone, without the window and without Qt: GPL 3, Jordan Sherer KN4CRD, the JS8Call-improved team and the WSJT Development Group.

- `modem.cpp` is what EasyRIG calls: read one period, make the tones of one frame.
- `qt/` holds small stand-ins for the few parts of Qt that the modem mentions.

The result is `libjs8.so`, which `easyrig/js8_worker.py` uses in a process of its own. Without it everything else works, only the page JS8 says that it is missing.

The texts are packed and read by `easyrig/js8text.py`, written after `Varicode.cpp` and `JSC.cpp` of JS8Call. `easyrig/js8words.txt.gz` is the word list from there. For 12,000 random messages the result was the same as that of the original.
