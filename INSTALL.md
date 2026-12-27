# Installing EasyRIG step by step

*[Deutsche Anleitung weiter unten](#deutsch)*

**You need:** a Raspberry Pi 4 or 5 (or a PC with Debian 11, Ubuntu 22.04, Linux Mint 21 or newer), a network connection and the USB cables to your devices.

A Mac can only run the [simulation](#try-it-without-a-radio) so far.

### 1. Prepare the Raspberry Pi

1. Write **Raspberry Pi OS Lite (64-bit)** to the SD card with the [Raspberry Pi Imager](https://www.raspberrypi.com/software/). In its settings enter `easyrig` as hostname, choose user name and password and switch on **SSH**.
2. Start the Pi and connect to it from your computer, with your own user name:

   ```sh
   ssh USER@easyrig.local
   ```

On a Linux PC just open a terminal.

### 2. Get EasyRIG

**As long as the repository is private:** on GitHub choose *Code*, *Download ZIP*, unpack it and copy the folder to the Pi. Run this on your computer, not on the Pi:

```sh
scp -r ~/Downloads/EasyRIG-main USER@easyrig.local:
```

Then on the Pi:

```sh
cd EasyRIG-main
sudo bash install.sh
```

**Once it is public** one line on the Pi is enough:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

The first installation takes several minutes, because Hamlib is built. At the end the script shows the address and a **six-digit code**.

### 3. First login

1. Open the address in the browser, usually <https://easyrig.local>.
2. The browser warns, because EasyRIG issued the certificate itself. Continue to the page.
3. Enter the code and choose your password.

### 4. Connect your devices

Plug everything in by USB, switch it on and open the settings:

1. **My station:** callsign and locator.
2. **Transceiver:** manufacturer, model, port and baud rate, then **Save and connect**.
3. **Rotor** and **Antenna:** only if you have them.
4. **Audio and spectrum:** choose the sound card, and an external SDR if you have one.

**Yaesu FTDX10:** one USB cable is enough. Take the "Enhanced COM Port" (usually the entry with `if00`), the baud rate set as CAT RATE in the radio, and "USB Audio CODEC" as sound card.

### 5. Optional

- **Remove the browser warning:** under **Access, HTTPS** choose **Download certificate** and import the file on your PC or phone as a trusted certificate authority.
- **SDRplay receiver:** its maker wants you to accept a licence, so this needs one extra step: `sudo bash /opt/easyrig/install.sh --sdrplay`
- **Club station:** switch on several users under **Users**.

### Afterwards

| | |
|---|---|
| Update | in the browser under ABOUT, or run `sudo bash /opt/easyrig/install.sh`; settings and logbook stay |
| Update while the repository is private | store a GitHub token once that may only read the contents of this repository: `sudo bash /opt/easyrig/install.sh --token` |
| Install the files of a folder as they are | in that folder: `sudo bash install.sh --local` |
| Forgotten administrator password | `sudo bash /opt/easyrig/install.sh --reset-password` |
| Remove | `sudo bash /opt/easyrig/install.sh --uninstall`, with `--purge` the logbook too |
| Messages if something goes wrong | `journalctl -u easyrig` |
| Ports | `/etc/easyrig.conf`; if 443 is taken, EasyRIG uses 8443 |

EasyRIG is made for the home network. For access from outside use a VPN such as WireGuard instead of opening a port in the router.

### Try it without a radio

On a Mac or Linux with Python 3.9 or newer, in the folder of EasyRIG:

```sh
./simulation.sh
```

Then open <https://localhost:8443>. The code is shown in the terminal.

---

## Deutsch

**Du brauchst:** einen Raspberry Pi 4 oder 5 (oder einen PC mit Debian ab 11, Ubuntu ab 22.04 oder Linux Mint ab 21), eine Netzwerkverbindung und die USB-Kabel zu deinen Geräten.

Auf dem Mac läuft bisher nur die [Simulation](#ohne-funkgerät-ausprobieren).

### 1. Raspberry Pi vorbereiten

1. **Raspberry Pi OS Lite (64-bit)** mit dem [Raspberry Pi Imager](https://www.raspberrypi.com/software/) auf die SD-Karte schreiben. In dessen Einstellungen `easyrig` als Hostnamen eintragen, Benutzername und Passwort festlegen und **SSH** einschalten.
2. Den Pi starten und vom eigenen Computer aus verbinden, mit deinem Benutzernamen:

   ```sh
   ssh BENUTZER@easyrig.local
   ```

Am Linux-PC genügt ein Terminal.

### 2. EasyRIG holen

**Solange das Repo privat ist:** auf GitHub *Code*, *Download ZIP* wählen, entpacken und den Ordner auf den Pi kopieren. Das läuft auf deinem Computer, nicht auf dem Pi:

```sh
scp -r ~/Downloads/EasyRIG-main BENUTZER@easyrig.local:
```

Danach auf dem Pi:

```sh
cd EasyRIG-main
sudo bash install.sh
```

**Sobald es öffentlich ist,** reicht auf dem Pi eine Zeile:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

Die erste Installation dauert einige Minuten, weil Hamlib gebaut wird. Am Ende zeigt das Script die Adresse und einen **sechsstelligen Code**.

### 3. Erste Anmeldung

1. Die Adresse im Browser öffnen, meistens <https://easyrig.local>.
2. Der Browser warnt, weil EasyRIG das Zertifikat selbst ausstellt. Trotzdem zur Seite weitergehen.
3. Den Code eingeben und dein Passwort festlegen.

### 4. Geräte verbinden

Alles per USB anstecken, einschalten und die Einstellungen öffnen:

1. **Meine Station:** Rufzeichen und Locator.
2. **Transceiver:** Hersteller, Modell, Anschluss und Baudrate, dann **Speichern und verbinden**.
3. **Rotor** und **Antenne:** nur, wenn vorhanden.
4. **Audio und Spektrum:** die Soundkarte wählen, und ein externes SDR, falls du eines hast.

**Yaesu FTDX10:** Ein USB-Kabel genügt. Den „Enhanced COM Port“ nehmen (meist der Eintrag mit `if00`), dazu die Baudrate, die im Gerät als CAT RATE eingestellt ist, und als Soundkarte „USB Audio CODEC“.

### 5. Nach Bedarf

- **Browserwarnung loswerden:** unter **Zugriff, HTTPS** auf **Zertifikat herunterladen** klicken und die Datei auf PC oder Handy als vertrauenswürdige Zertifizierungsstelle importieren.
- **SDRplay-Empfänger:** Der Hersteller will eine Lizenz bestätigt haben, deshalb ein eigener Schritt: `sudo bash /opt/easyrig/install.sh --sdrplay`
- **Klubstation:** mehrere Benutzer unter **Benutzer** einschalten.

### Danach

| | |
|---|---|
| Aktualisieren | im Browser unter ABOUT oder mit `sudo bash /opt/easyrig/install.sh`; Einstellungen und Logbuch bleiben |
| Aktualisieren, solange das Repo privat ist | einmal ein GitHub-Token hinterlegen, das nur den Inhalt dieses Repos lesen darf: `sudo bash /opt/easyrig/install.sh --token` |
| Dateien aus einem Ordner unverändert installieren | in diesem Ordner: `sudo bash install.sh --local` |
| Administrator-Passwort vergessen | `sudo bash /opt/easyrig/install.sh --reset-password` |
| Entfernen | `sudo bash /opt/easyrig/install.sh --uninstall`, mit `--purge` auch das Logbuch |
| Meldungen, wenn etwas nicht klappt | `journalctl -u easyrig` |
| Ports | `/etc/easyrig.conf`; ist 443 belegt, nimmt EasyRIG 8443 |

EasyRIG ist für das Heimnetz gedacht. Für Zugriff von außen ein VPN wie WireGuard nutzen und keinen Port im Router öffnen.

### Ohne Funkgerät ausprobieren

Am Mac oder unter Linux mit Python ab 3.9, im Ordner von EasyRIG:

```sh
./simulation.sh
```

Dann <https://localhost:8443> öffnen. Der Code steht im Terminal.
