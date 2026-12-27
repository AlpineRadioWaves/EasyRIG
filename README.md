# EasyRIG

Remote control of an amateur radio station in the browser: a Raspberry Pi (or any Linux PC) sits next to the radio, everything is operated on a web page. The radio can still be used locally at the same time.

*[Deutsch weiter unten](#deutsch)*

**This version only receives.** It contains no command that keys the transmitter. Transmitting follows together with the SWR stop and the other safeguards.

| Works now | Planned |
|---|---|
| CAT control for all transceivers supported by Hamlib 4.7.2; the page only shows what the connected radio can do | Transmitting with SWR stop |
| Frequency, band, mode, VFO A/B, A=B, filter, shift, notch, RF gain, mic gain, compressor, power, S-meter | |
| ALC, compressor, power and SWR display while someone transmits at the radio | FT8 / FT4 / FT2 |
| Receive audio and audio waterfall | Winlink with VARA |
| Logbook with ADIF and CSV export and ADIF import | DX cluster, POTA / SOTA / BOTA / TOTA / WWFF, propagation |
| Spectrum and waterfall from an external SDR that follows the transceiver: everything with a SoapySDR driver (RTL-SDR, SDRplay, Airspy, HackRF, LimeSDR, Pluto ...) or rtl_tcp in the network | |
| HTTPS with a self-signed certificate, password login | |
| Club station: several users with their own logbook and accounts and a common logbook under the club callsign, one at the station at a time, with a time limit | |
| Name, location and locator from QRZ.com and HamQTH with your own accounts | |
| QSO upload to Wavelog / Cloudlog and Club Log | |
| German, English, French, Spanish, Portuguese, Dutch, Danish, Swedish, Norwegian, Russian, Chinese, Japanese, Korean | |

## Installation

Raspberry Pi OS, Debian 11 or newer, Ubuntu 22.04 or newer, Linux Mint 21 or newer:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

This line needs a public repository. While it is private, get the files with `git clone` or as a ZIP, then run in that folder:

```sh
sudo bash install.sh
```

The script installs the packages, builds Hamlib, sets up the service and finally shows the address and a six-digit code. Open the address, enter the code and choose your password. Then select transceiver, port and sound card in the settings.

| | |
|---|---|
| Update | in the browser under ABOUT, or run the same script again: it fetches the latest version, settings and logbook stay |
| Update while the repository is private | store a GitHub token with read access once: `sudo bash /opt/easyrig/install.sh --token` |
| SDRplay receiver | its driver comes from the maker, who asks to accept a licence: `sudo bash /opt/easyrig/install.sh --sdrplay` |
| Forgotten password | `sudo bash /opt/easyrig/install.sh --reset-password` |
| Remove | `sudo bash /opt/easyrig/install.sh --uninstall` (add `--purge` to delete the logbook too) |
| Messages | `journalctl -u easyrig` |
| Ports | `/etc/easyrig.conf` |

If port 443 is taken, EasyRIG uses 8443.

### Certificate

The browser warns on the first visit because EasyRIG issued the certificate itself. The settings page offers a file; import it on your PC or phone as a trusted certificate authority and the warning disappears. Its key stays on your computer and it is only valid for the names and addresses of this one.

EasyRIG is made for the home network. For access from outside use a VPN such as WireGuard instead of opening a port in the router.

### Yaesu FTDX10

One USB cable carries control and audio. Choose the "Enhanced COM Port" (usually the entry with `if00`), the baud rate set as CAT RATE in the radio menu, and "USB Audio CODEC" as sound card.

## Try it without a radio

```sh
./simulation.sh
```

Works on Mac and Linux with Python 3.9 or newer, with a simulated transceiver, rotator and UltraBeam at <https://localhost:8443>. The code is shown in the terminal.

## Tests

```sh
python3 -m unittest discover tests
```

Needs `aiohttp`, `openssl` and, for the radio tests, Hamlib. `tests/fake_ftdx10.py` plays an FTDX10 on a virtual serial line.

---

## Deutsch

Fernsteuerung einer Amateurfunkstation im Browser: Ein Raspberry Pi (oder ein beliebiger Linux-PC) steht beim Funkgerät, bedient wird alles über eine Webseite. Das Gerät bleibt gleichzeitig vor Ort bedienbar.

**Diese Version empfängt nur.** Sie enthält keinen Befehl, der den Sender tastet. Senden folgt zusammen mit SWR-Stopp und den anderen Schutzfunktionen.

### Installation

Raspberry Pi OS, Debian ab 11, Ubuntu ab 22.04, Linux Mint ab 21:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

Diese Zeile braucht ein öffentliches Repo. Solange es privat ist, die Dateien mit `git clone` oder als ZIP holen und in diesem Ordner starten:

```sh
sudo bash install.sh
```

Am Ende zeigt das Script die Adresse und einen sechsstelligen Code. Adresse öffnen, Code eingeben, Passwort festlegen. Danach in den Einstellungen Transceiver, Anschluss und Soundkarte wählen.

- **Aktualisieren:** im Browser unter ABOUT oder dasselbe Script noch einmal starten. Es holt die neueste Version, Einstellungen und Logbuch bleiben.
- **Aktualisieren, solange das Repo privat ist:** einmal ein GitHub-Token mit Leserecht hinterlegen: `sudo bash /opt/easyrig/install.sh --token`
- **SDRplay-Empfänger:** Der Treiber kommt vom Hersteller, der eine Lizenz bestätigt haben will: `sudo bash /opt/easyrig/install.sh --sdrplay`
- **Passwort vergessen:** `sudo bash /opt/easyrig/install.sh --reset-password`
- **Entfernen:** `sudo bash /opt/easyrig/install.sh --uninstall` (mit `--purge` auch das Logbuch)
- **Meldungen:** `journalctl -u easyrig`

**Zertifikat:** Beim ersten Aufruf warnt der Browser, weil EasyRIG das Zertifikat selbst ausstellt. Die Datei aus den Einstellungen auf PC oder Handy als vertrauenswürdige Zertifizierungsstelle importieren, dann verschwindet die Warnung.

**Von unterwegs:** EasyRIG ist für das Heimnetz gedacht. Für Zugriff von außen ein VPN wie WireGuard nutzen und keinen Port im Router öffnen.

**Yaesu FTDX10:** Ein USB-Kabel überträgt Steuerung und Ton. Den „Enhanced COM Port“ wählen (meist der Eintrag mit `if00`), dazu die Baudrate, die im Gerät als CAT RATE eingestellt ist, und als Soundkarte „USB Audio CODEC“.

**Ohne Funkgerät ausprobieren (Mac oder Linux):** `./simulation.sh`, dann <https://localhost:8443> öffnen.

## Licence

GPL-3.0, see [LICENSE](LICENSE). Font: B612, SIL Open Font License. The UltraBeam protocol comes from [UltraBeam-RCU-01-Controller](https://github.com/AlpineRadioWaves/UltraBeam-RCU-01-Controller). Country data: AD1C Country Files, see [countries.LICENSE.txt](easyrig/countries.LICENSE.txt).
