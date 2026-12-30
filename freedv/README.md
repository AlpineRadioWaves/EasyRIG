# FreeDV

`build.sh` fetches and builds, at fixed versions:

- [rade_c](https://github.com/freedv/rade_c), the RADE V2 waveform: BSD 2-Clause, Peter B Marks, David Rowe and the FreeDV team. It fetches Opus 1.6.1 (BSD 3-Clause) from xiph.org and checks its SHA-256.
- the callsign part of [freedv-backend](https://github.com/freedv/freedv-backend): BSD 2-Clause, Mooneer Salem.

The result are two libraries that `easyrig/freedv_worker.py` uses in a process of its own. Without them everything else works, only the page FREEDV says that they are missing.
