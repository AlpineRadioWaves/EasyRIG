# EasyRIG

Remote control of an amateur radio station in the browser: a Raspberry Pi (or any Linux PC) sits next to the radio, everything is operated on a web page. The radio can still be used locally at the same time.

*[Deutsch weiter unten](#deutsch)*

📄 **Installation guide with pictures (PDF):** [English](docs/EasyRIG-Installation-EN.pdf) · [Deutsch](docs/EasyRIG-Installation-DE.pdf)

📄 **User manual (PDF):** [English](docs/EasyRIG-Manual-EN.pdf) · [Deutsch](docs/EasyRIG-Bedienung-DE.pdf)

**Transmitting is locked until you allow it** in the settings under *Transmit and safety*. It has only been tried with a simulated radio so far, so please start with a dummy load and low power, see the [guide](INSTALL.md#6-transmitting).

| Works now | Planned |
|---|---|
| CAT control for all transceivers supported by Hamlib 4.7.2; the page only shows what the connected radio can do | |
| FT8, FT4, FT2, JT9, JT65, FST4 and Q65 with automatic sequence as in WSJT-X, Hound, SuperHound and Fox for DXpeditions, two windows, marks for new countries, asks before logging; Auto-Level keeps the ALC below 5 % (tested with simulated radios only) | |
| Ultrabeam (old controller and RCU-06) and SteppIR (SDA 100, SDA 2000): follows the transceiver, moves by hand in steps of 25, 50 and 100 kHz, offset for ice on the antenna | |
| An assistant for the first setup, for the administrator and for each user; finds the port of the radio by itself (tested with a simulated FTDX10) | |
| Dark and light theme, 18 languages, top row always in sight | |
| Access from outside the local network can be switched off, for each user local, remote or both | |
| Load, updates, restart, power off and a terminal for the computer, sets of settings to save and load (home, at a friend’s), export and import of all settings, in the settings under SYSTEM | |
| Both VFOs and split; at radios with a second receiver (FTDX101, IC-7610, TS-990S and others) they are called MAIN and SUB, can be switched on together and sound in stereo, MAIN left and SUB right | |
| Telegraphy: typed text and texts on F1 to F8 with callsign, name and report from the log, sidetone and practice in the browser, the arrow keys as paddle or straight key; stop at once with ESC; keys the radio through RTS or DTR of a serial port | Decoding received CW, a real paddle |
| CW decoder: reads the strongest or a chosen signal with its speed, tuning help with waterfall and scale, "Zero in" puts the radio exactly on the signal, a click on a callsign puts it into the log | |
| PSK31, PSK63, PSK125, QPSK31 and QPSK63: a list of all signals in the passband, picture of the phase, AFC, texts on F1 to F8, sending while typing, own power limit; sent as tones in the data mode of the radio (tested against fldigi in both directions, not on the air yet) | |
| RTTY with 45.45, 50 and 75 baud: waterfall, tuning cross, click on a signal, AFC, texts on F1 to F8, sending while typing, own power limit; sent as tones (AFSK) in the data mode of the radio (tested between two simulated stations and against minimodem, not on the air yet) | Keying the RTTY mode of the radio (FSK) |
| FreeDV: digital voice with RADE V2, receiving and transmitting, with callsign, SNR and tuning help; built on the Pi during the installation from the sources of the FreeDV project | FreeDV Reporter |
| JS8: typed messages compatible with JS8Call, in the speeds Slow, Normal, Fast, Turbo and Ultra; stations heard, conversations, queries, relaying, mailbox, automatic answers and beacon (what goes by itself is off at first), own power limit; built on the Pi during the installation from the sources of JS8Call (tested with generated signals, not on the air yet) | Groups, APRS |
| WSPR and FST4W: beacon with little power, list of the stations heard with distance and direction, reports to WSPRnet if switched on (tested with simulated radios only) | |
| SSTV: Martin M1/M2, Scottie S1/S2/DX, Robot 36/72, PD50/90/120/160/180; the mode is recognised, slant is corrected by itself, late entry, callsign behind the picture (FSK ID); pictures from a file or the webcam with text and templates, own power limit; on request also without an open browser (tested with simulated stations and against PySSTV, not on the air yet) | Digital SSTV (DRM) |
| Transmitting voice with the microphone in the browser; stop at high SWR, maximum time, power limit, allowed bands, receive at once when the connection breaks | |
| Leading a net: stations check in, are called in turn for any number of rounds and go into the log once each at the end | |
| Frequency, band, mode (right-click for the variants), antenna connector with own names and allowed transmit bands, VFO A/B, A=B, filter, shift, notch, RF gain, preamplifier (IPO, AMP), attenuator, DNR, noise blanker, automatic notch, mic gain, compressor, equalizer for the voice with profiles, power, S-meter with peak hold | |
| ALC, compressor, power and SWR display while someone transmits at the radio | |
| Receive audio and audio waterfall | |
| Winlink like a modern mail program: folders, search, attachments, address book, position report, the forms of Winlink, several callsigns with separate mailboxes, stations as list and map with the probability to reach them ([VOACAP](https://github.com/jawatson/voacapl)), own frequencies; connection over the internet (Telnet) or with a PACTOR modem of SCS from the PTC-II on, with [Pat](https://getpat.io) (tested with an invented modem so far, not with a real one), or over packet radio with the sound card and [Direwolf](https://github.com/wb2osz/direwolf) (tested between two Direwolfs, not on the air yet), or over VARA HF and VARA FM with the compatible modem [xara](https://github.com/CowboyPilot/xara) (tested between two of these modems, not on the air yet), or over ARDOP with [ardopcf](https://github.com/pflarue/ardop) (the same) | Winlink forms |
| Logbook with import (ADIF, Cabrillo) and export (ADIF, Cabrillo, CSV) | |
| LoTW: QSOs are signed with TQSL and sent, confirmations are fetched (tested with an imitated server only) | |
| Awards: 32 of them counted from the logbook (DXCC, WAZ, WPX, WAS, DOK, xOTA …), worked and confirmed for each band, and what is still missing | |
| xOTA: spots of BOTA, POTA, SOTA, TOTA and WWFF with filters; a click tunes the radio and takes callsign and reference into the log, a click on the reference opens its page | |
| Weather at the station above the clock: temperature, wind, sunrise and sunset; a click opens forecast, air quality, moon and rain radar, data from Open-Meteo.com (CC BY 4.0) and RainViewer, which get the place of the station rounded to about a kilometre | |
| Map of the time zones behind the clock; local time of the other station and rotator by short or long path when logging | |
| Space weather: rating of the HF bands for the own location, solar and geomagnetic values, history and 27-day forecast, data from NOAA SWPC; live pictures and 48-hour film of the sun, courtesy of NASA/SDO and the AIA, EVE, and HMI science teams | |
| Warning close to and beyond the band limits, depending on the mode | |
| DX cluster with filters that can be saved, as a list or as a world map with grey line, sun and moon; new countries, bands and modes in colour; a click tunes the radio and takes over the callsign; spotting a station yourself | |
| One or two USB webcams to keep an eye on the station; pictures are only transmitted while somebody looks | |
| Safe against power failures: everything is on the disk at once, a daily backup for 7 days, damaged files are replaced by the last good copy; an additional copy on a USB stick | |
| Spectrum and waterfall or a 3D picture from an external SDR that follows the transceiver: everything with a SoapySDR driver (RTL-SDR, SDRplay, Airspy, HackRF, LimeSDR, Pluto ...) or rtl_tcp in the network; also from Icom radios with a spectrum of their own, or drawn from the spots of the DX cluster; callsigns of the spots over the picture | |
| HTTPS with a self-signed certificate, password login | |
| Club station: several users with their own logbook and accounts and a common logbook under the club callsign, one at the station at a time, with a time limit | |
| Name, location and locator from QRZ.com and HamQTH with your own accounts | |
| QSO upload to Wavelog / Cloudlog, Club Log and the logbook of QRZ.com | |
| German, English, French, Spanish, Portuguese, Italian, Dutch, Danish, Swedish, Norwegian, Czech, Polish, Croatian, Hungarian, Russian, Chinese, Japanese, Korean | |

## Installation

**[Step-by-step guide](INSTALL.md)** for Raspberry Pi OS, Debian, Ubuntu and Linux Mint, with updates, certificate and help.

To try it without a radio on Mac or Linux: `./simulation.sh`, then open <https://localhost:8443>.

## USB box for paddle, PTT and VFO knob

[EasyRIG Key](box/README.md): firmware and wiring for a Raspberry Pi Pico. **Untested with real parts**, and EasyRIG does not use it yet.

## Tests

```sh
python3 -m unittest discover tests
```

Needs `aiohttp`, `openssl` and, for the radio tests, Hamlib. `tests/fake_ftdx10.py` plays an FTDX10 on a virtual serial line.

---

## Deutsch

📄 **Installationsanleitung mit Bildern (PDF):** [Deutsch](docs/EasyRIG-Installation-DE.pdf) · [Englisch](docs/EasyRIG-Installation-EN.pdf)

📄 **Bedienungsanleitung (PDF):** [Deutsch](docs/EasyRIG-Bedienung-DE.pdf) · [Englisch](docs/EasyRIG-Manual-EN.pdf)

Fernsteuerung einer Amateurfunkstation im Browser: Ein Raspberry Pi (oder ein beliebiger Linux-PC) steht beim Funkgerät, bedient wird alles über eine Webseite. Das Gerät bleibt gleichzeitig vor Ort bedienbar.

**Senden ist gesperrt, bis du es freigibst** (Einstellungen, *Senden und Schutz*). Bisher ist es nur mit einem nachgebildeten Funkgerät erprobt, beginne also bitte mit einer Dummyload und wenig Leistung, siehe [Anleitung](INSTALL.md#6-senden).

### Installation

**[Anleitung Schritt für Schritt](INSTALL.md#deutsch)** für Raspberry Pi OS, Debian, Ubuntu und Linux Mint, samt Updates, Zertifikat und Hilfe.

Ohne Funkgerät ausprobieren (Mac oder Linux): `./simulation.sh`, dann <https://localhost:8443> öffnen.

### USB-Box für Paddle, PTT und VFO-Knopf

[EasyRIG Key](box/README.md#deutsch): Firmware und Anschlussplan für einen Raspberry Pi Pico. **Noch nicht mit echten Teilen getestet**, und EasyRIG nutzt sie noch nicht.

## Licence

GPL-3.0, see [LICENSE](LICENSE). For Winlink the installer downloads [Pat](https://github.com/la5nta/pat) and [xara](https://github.com/CowboyPilot/xara), both MIT licence (VARA itself is a product of EA5HVK, who has nothing to do with EasyRIG or xara), builds the modem for ARDOP, [ardopcf](https://github.com/pflarue/ardop), MIT licence, from the source in [ardop](ardop), and installs Direwolf, GPL, and voacapl (VOACAP by NTIA/ITS, not subject to copyright; changes CC0); for the spectrum of the FT-710 over USB it downloads LibFT4222, which belongs to FTDI and is under its own licence, and how to read it comes from wfview and [n1mm-scope-bridge](https://github.com/Reid-n0rc/n1mm-scope-bridge), GPL-3.0; the build for Apple silicon lies in [mac](mac), with its [licences](mac/LICENSES.txt). Font: B612, SIL Open Font License. The control of Ultrabeam and SteppIR comes from [UltraBeam-SteppIR-App](https://github.com/AlpineRadioWaves/UltraBeam-SteppIR-App). Country data: AD1C Country Files, see [countries.LICENSE.txt](easyrig/countries.LICENSE.txt). Lists of the awards: [Wavelog](https://github.com/wavelog/wavelog), MIT, and the ADIF specification, see [awards.LICENSE.txt](easyrig/awards.LICENSE.txt). Flags: [flag-icons](https://github.com/lipis/flag-icons), MIT, see [LICENSE.txt](easyrig/static/flags/LICENSE.txt). World map: [Natural Earth](https://www.naturalearthdata.com/), public domain. Terminal: [xterm.js](https://github.com/xtermjs/xterm.js), MIT, see [LICENSE.txt](easyrig/static/xterm/LICENSE.txt).
