# Installing EasyRIG step by step

*[Deutsche Anleitung weiter unten](#deutsch)*

**New to Linux?** Take the illustrated guide for beginners as PDF: **[English](docs/EasyRIG-Installation-EN.pdf)** · **[Deutsch](docs/EasyRIG-Installation-DE.pdf)**

**Installed already?** The user manual explains all pages: **[English](docs/EasyRIG-Manual-EN.pdf)** · **[Deutsch](docs/EasyRIG-Bedienung-DE.pdf)**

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

One line on the Pi is enough:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

The first installation takes several minutes, because Hamlib and some modems are built. At the end the script shows the address and a **six-digit code**.

All modems and programs for the digital modes are installed at once: FT8 and its relatives, WSPR, JS8call, FreeDV, SuperFox, Pat, VARA, ARDOP and packet radio. The script checks each of them, tries twice more if one is missing, and lists them all at the end. If something is still missing there, for example because the internet was down, run `sudo bash /opt/easyrig/install.sh` again; it only makes up for what is missing.

### 3. First login

1. Open the address in the browser, usually <https://easyrig.local>.
2. The browser warns, because EasyRIG issued the certificate itself. Continue to the page.
3. Enter the code, your callsign and a password. You become the administrator. A club station is added afterwards under **Users**. With **Users** switched on, the callsign is the user name for logging in. Installations from before version 0.66 keep the name **admin** until you change it to your callsign under **Users** with **Edit**.

### 4. Connect your devices

Plug everything in by USB and switch it on **before** the first login. An assistant then guides you through these steps. You can skip each of them, and start the assistant again in the settings under **My account**. Everything is also found in the settings:

1. **Station:** callsign, locator and IARU region. The rating of the bands under Propagation needs the locator, the warning at the band limits the region.
2. **Transceiver:** choose manufacturer and model and press **Find port**. EasyRIG asks the free USB ports one after the other, which can take up to two minutes. Unplug any interface that keys the PTT through a serial port first. If nothing is found, choose port and baud rate yourself and press **Save and connect**.
3. **Rotor** and **Antenna:** only if you have them. **Find port** works here, too, after the transceiver has been set up: EasyRIG only asks for direction or status, nothing moves. Boxes that never answer have to be chosen by hand. With a parking position the rotator panel shows a sign P that turns there. **End stop** is 0° for most rotators. Enter the **Overlap** (often 45°) only if your rotator has one and the control box is set to 450°: EasyRIG then turns on beyond north if that is the shorter way. For the cable of the antenna see [Ultrabeam and SteppIR](#ultrabeam-and-steppir).
4. **Audio and spectrum:** choose the sound card, and an external SDR if you have one.

**Yaesu FTDX10:** one USB cable is enough. Take the "Enhanced COM Port" (usually the entry with `if00`), the baud rate set as CAT RATE in the radio, and "USB Audio CODEC" as sound card.

**Yaesu FTDX101, menu of the radio (FUNC):**

- OPERATION SETTING, GENERAL: CAT RATE **38400 bps** (as in EasyRIG), CAT TIME OUT TIMER **100 msec**, CAT RTS **ON**.
- RADIO SETTING, MODE PSK/DATA: DATA MOD SOURCE **REAR**, REAR SELECT **USB**, RPORT GAIN **10** (**5** if the ALC still moves). Higher values overdrive the transmitter. EasyRIG shows this value on the page FT8 / FT4 / FT2 below the levels, where it can be changed, too.
- RPTT SELECT stays on **DAKY** in all modes, because EasyRIG switches to transmit through CAT. With RTS or DTR the radio could transmit as soon as the port is opened.
- MODE AM and MODE FM, if used: MOD SOURCE **REAR**, REAR SELECT **USB**. In SSB EasyRIG switches the source itself.
- For the spectrum through the SCU-LAN10 nothing has to be set in the radio.

**Switching the radio on and off:** the small switch in the top row does it for FTDX10, FTDX101, FT-710, FT-991, FT-891, IC-7300, IC-7610 and IC-9700 if they are connected with their own USB cable. The power supply has to stay on. Try it once while somebody is at the radio: switch it off, wait until "off" is shown, and switch it on again. That takes up to 40 seconds.

#### Ultrabeam and SteppIR

- **Ultrabeam, old controller:** normal 9-pin serial cable with all wires and a USB to RS-232 adapter, on the RS-232 socket for the radio or PC, not on the port for firmware upgrades. Adapter and cable must carry DTR (pin 4).
- **Ultrabeam RCU-06:** a USB cable is enough. EasyRIG recognizes the controller and its limits.
- **SteppIR SDA 100 and SDA 2000:** socket **Data Out**, USB to RS-232 adapter and a cable with three wires. ⚠️ **Connect only pins 2, 3 and 5**, with 2 and 3 crossed. Other pins can carry voltage, a fully wired cable can cause damage. On the SDA 2000 the type of radio must not be OFF. EasyRIG finds the baud rate and switches AUTOTRACK on when it sets a frequency. A radio on **Data In** would move the antenna, too, so use only one of the two.

The panel shows the frequency of the antenna. After **Retract** it shows `--.---`, EasyRIG does not transmit on the bands of the antenna and does not follow the radio until you press **Move to**. If you retract the elements in the menu of the controller itself, EasyRIG may not notice.

RCU-06 and SteppIR were built from the published descriptions and only tested with simulated controllers so far. Reports are welcome.

### 5. Optional

- **Remove the browser warning:** in SYSTEM under **Access, HTTPS** (without administrator rights: **Password**) choose **Download certificate** and import the file on your PC or phone as a trusted certificate authority.
- **No warning from outside: certificates from Let's Encrypt.** In SYSTEM under **Access, HTTPS** switch on **Get and renew certificates from Let's Encrypt** and enter the host names, for example the DynDNS address. Let's Encrypt checks from the internet, so at the router either port 443 has to lead to the HTTPS port of EasyRIG all the time, or port 80 to its HTTP port; one of the two is enough. Port 80 of EasyRIG only answers this check and leads on to HTTPS. A certificate for the public IP address is possible, too. It is only good for six days, so EasyRIG must not be switched off for long. If no host name leads to the address, EasyRIG asks api.ipify.org for it. For local addresses such as 192.168.x.x and *easyrig.local* no public authority issues certificates, there the one of EasyRIG stays.
- **Your own certificate** from elsewhere: in the same place choose the certificate with its intermediate certificates and the private key, or one .pfx file, and **Upload certificate**. It counts at once for the names in it. EasyRIG reminds you two weeks before the end. The daily backup does not contain the certificate.
- **Yaesu SCU-LAN10** (FTDX10, FTDX101, FT-710) for the spectrum: ACC socket of the transceiver to the SCU-LAN10, the SCU-LAN10 to the network, the USB cable of the transceiver stays at the computer of EasyRIG. Then choose it under **Audio and spectrum** and enter address and login.
- **Spectrum of the Yaesu FT-710 over USB:** no other device is needed. At the radio set OPERATION SETTING > GENERAL > SCU-LAN10 to ON, switch it off and on and unplug the USB cable for a moment. Then choose **FT-710 (USB)** under **Audio and spectrum**. Only one program at a time can read this spectrum. The installer downloads the library of the maker of the USB chip (FTDI) for it.
- **SDRplay receiver:** its maker wants you to accept a licence, so this needs one extra step: `sudo bash /opt/easyrig/install.sh --sdrplay`
- **Club station:** switch on several users under **Users** and add the club station there as a user with its callsign and the tick **Club station**. The common logbook runs under this callsign. Its password may stay empty, then nobody can sign in with it. The owner himself can be the club station instead: switch it on for him under **Edit**. At most one administrator and one user are logged in at the same time, never two administrators; whoever logs in as an administrator while another one is there is asked whether to log that one out. The switch **Allow two logins at the same time** decides whether it stays like this or whether only one person may be at the station. In that case the login page shows only this notice and no fields while the station is in use. With **Log out when inactive** everybody is logged out who does not click, type, transmit or log a QSO for 30 minutes (adjustable); EasyRIG asks one minute before. The login page shows the callsign of whoever is using it, but not on the open internet. For each user you choose the logbooks, the access and the bands he may transmit on. A **QSL manager** works with all logbooks; without any allowed band he does not occupy the station. The first account from the setup is the **Owner**: it always has every right and sees all logbooks, too.

#### Email for forgotten passwords

SETTINGS > SYSTEM > sending email. EasyRIG finds port and encryption by itself. The user name is the full address.

- **GMX:** server `mail.gmx.net`. In the webmail, switch on access by POP3 and IMAP in the email settings; without it GMX refuses even the right password. With two-factor authentication you also need an application-specific password.
- **Gmail:** server `smtp.gmail.com`. The normal Google password does not work. Switch on 2-Step Verification, create an app password at `myaccount.google.com/apppasswords` and enter that.

### 6. Transmitting

Transmitting is locked at first. The very first time, connect a **dummy load** and stay within reach of the radio:

1. Under **Station** choose your IARU region.
2. Set the time-out timer (TOT) at the radio itself. It still works if the computer fails, and it is a must if you switch off the time limit of EasyRIG (*Maximum time* 0).
3. Under **Station > Transmit and safety** allow transmitting, set *Maximum power* to 10 % for each mode and switch on only the bands you have an antenna for.
4. On the page **PHONE** switch **Mic** on at **Computer audio**, talk and set **Mic gain** so that the level meter beside it stays green, hold **PTT** or the up arrow key and watch power, ALC and SWR.
5. Pull the network cable of your PC while transmitting: the radio has to switch to receive after about one second.

**Spectrum:** Under SETTINGS, **Audio and spectrum** you choose where it comes from. Icom radios with a spectrum of their own (for example IC-7300, IC-7610, IC-705, IC-9700) send it over the USB cable: choose 115200 baud, and in the menu of the radio set *CI-V USB Port* to *Unlink from [REMOTE]* and *CI-V USB Baud Rate* to 115200 or Auto.

**Backup:** Once a day EasyRIG makes a copy on the computer itself and keeps the last 7 days. If a USB stick is plugged in, an additional copy goes into the folder *EasyRIG-Backup*. With it you can set up everything again after the memory card has failed: install EasyRIG, import the file *easyrig-settings.json* under SETTINGS, SYSTEM, Backup, import the *.adi* file in the LOGBOOK and enter the passwords of the services again, because they are not on the stick.

**Equalizer:** The symbol **EQ** at **Computer audio** opens it. Best record a sample first and adjust while listening, nothing is transmitted. Then check the ALC again while transmitting into the dummy load, raised bands make the signal louder.

**Yaesu FTDX10:** in SSB EasyRIG switches the audio source by itself while transmitting. Set **RPORT GAIN SSB** in the settings under **Transceiver** so that the ALC only moves a little.

**Yaesu FTDX101:** the same as with the FTDX10. EasyRIG switches the receivers MAIN and SUB on and off. With both on, also in split, you hear MAIN on the left and SUB on the right.

**Other radios with two receivers** (IC-7610, TS-990S ...): the sound card has to deliver MAIN on the left and SUB on the right channel, which is usually the default. If the right side stays silent, switch on the second receiver (Dualwatch) at the radio.

#### Leading a net

1. On the page PHONE switch from **QSO** to **NET**, give the net a name and press **Start net**.
2. Type the callsign of each station that checks in and press Enter. Name and location come from your log or the callbook.
3. The large field shows who is on. **Done, next station** goes on, **Later** puts a station off to the end of the round. A click on a callsign calls that station at once.
4. **Next round** begins again with everybody. The sign with the door checks a station out; it still goes into the log.
5. **End net** puts each station into the log once, with the time of its check-in and the name of the net in the comment.

#### CW

EasyRIG keys the radio like a morse key, through the line DTR or RTS of a serial port. That port must not be the one for CAT. Keep the **dummy load** connected for the first test:

1. **Yaesu FTDX10, FTDX101:** no other cable is needed, the USB cable has a second port. In the CW menu of the radio set **PC KEYING** to DTR.
2. In the settings under **Transmit and safety**, at **CW keying**, choose the "Standard COM Port" (usually the entry with `if01`) and the same line. If the radio is in CW, press **Connect keying** on the page **CW**; EasyRIG briefly changes to another mode for that.
3. Open the page **CW**, the radio changes to CW by itself. Type a text and press **Send**. Then test **Stop (ESC)** and closing the browser while transmitting: the radio has to switch to receive.

**Reading along:** the field **Receive** shows the text of the strongest signal. The scale says whether the signal is higher or lower than the pitch of the radio; **Zero in** puts the radio exactly on it, with **Zero in automatically** this happens by itself as soon as the signal can be read. After you have transmitted that rests until you choose another frequency, so that you do not leave the frequency on which the other station listens. A click into the waterfall reads another signal, **Strongest signal** goes back. The decoder needs a few seconds to find the speed. A click on a callsign puts it into the log form.

**Keying by hand:** on the page **CW** choose at **Keys ← →** *Paddle* (iambic A or B) or *Straight key*. You hear the sidetone at once, the radio follows a little later (a buffer of 0.05 seconds in your own network and 0.15 from outside, more on a bad connection), so that the network does not spoil your rhythm. Try it with **Practice** first. If the connection breaks while the key is down, the key comes up after less than half a second.

When the port is opened the radio may send a short pulse in CW, so EasyRIG only opens it in other modes and keeps it open. BK-IN OFF at the radio does **not** prevent transmitting through USB; for practice without a signal use the switch **Practice**. Radios with only one USB port for CAT and keying (such as the IC-7300) are not supported for CW yet, unless they get a separate keying interface.

#### PSK

PSK31 and its relatives also go through the sound card, no other cable is needed. You find them mostly around 14.070, 7.040 or 3.580 MHz (dial frequency, data mode of the upper sideband).

1. In the settings under **Transmit and safety** set *Maximum power* for **DIGI-MODES**, at most 50 %, better less.
2. Open the page **DIGI-MODES** and choose **PSK** on the left below the transceiver panel, the radio changes to DATA-U and to the PSK frequency of the band by itself. After some seconds *All signals* lists everybody who is heard; a click on a line tunes to it. PSK31 is called BPSK31 here, that is the usual one.
3. With the **dummy load** connected press **F1** and let it send for a while: **Auto-Level** finds the level at which the ALC stays below 5 % and keeps it for each band. Without Auto-Level reduce the level at **Transmit** on the right until the ALC does **not move at all**. With too much level PSK gets wide and disturbs others. Switch the compressor of the radio off for data modes. Then test **Stop (ESC)** and closing the browser while transmitting.

#### LoTW

1. In TQSL on your computer open the tab **Callsign Certificates**, select your callsign and save the certificate as a `.p12` file. A password for it is optional.
2. In EasyRIG open **SETTINGS > My account > Third Party Integration > LoTW** and choose this file. It stays on the device and is not part of the backup, so keep the original.
3. Switch on sending only if Wavelog or another program does not send to LoTW already.

**QRZ.com Logbook:** Under **Third Party Integration > QRZ.com Logbook** enter the callsign and the API key. The key is at logbook.qrz.com under Settings of the logbook; QRZ.com only accepts it with a subscription, XML level or higher. Treat it like a password.
4. For the confirmations enter user name and password of your LoTW account, save, and press **Fetch confirmations now**. Later this happens once a day by itself.

TQSL is installed together with EasyRIG; its window is not needed.

#### Awards

The page **AWARDS** counts from your logbook. For confirmations, states, zones and DOKs import a complete ADIF file once under **LOGBOOK > Import / Export**, for example an export of Wavelog; QSOs that are already there are completed and not entered twice. The report of LoTW (lotwreport.adi) can be imported the same way. By hand it is possible with the pencil of a QSO under **For awards**.

#### SSTV

1. In the settings under **Transmit and safety** set *Maximum power* for **SSTV**. A picture is full power for up to two minutes, 50 % is a good value for most radios.
2. Open the page **SSTV**. The radio changes to DATA and to the picture frequency of the band, on 20 m that is 14230 kHz. Pictures begin by themselves. The line **Tuning** shows how far beside the frequency you are, **Tune in** corrects it, also in the middle of a picture. Mode and offset are recognised without the beginning as well; for very weak signals choose the mode and press **Begin now**.
3. With the **dummy load** connected send a picture in Robot 36 and test **Stop (ESC)**.

With the switch *Also receive without an open browser* EasyRIG collects pictures as long as the radio stands on a picture frequency, also at 145.800 MHz for the space station.

#### RTTY

EasyRIG sends RTTY as two tones through the sound card, like FT8, so it needs no other cable:

1. In the settings under **Transmit and safety** set *Maximum power* for **DIGI-MODES**. RTTY is full power all the time while it sends; 50 % is a good value for most radios. In DIGI-MODES the power control goes only up to there; on another page your earlier setting is back.
2. Open the page **DIGI-MODES** and choose **RTTY** on the left below the transceiver panel, the radio changes to DATA-L and to the RTTY range of the band by itself. Click on a signal in the waterfall. The tuning cross shows two lines at right angles when it fits. If only nonsense appears although it fits, try **Reverse**, then another shift.
3. With the **dummy load** connected press **F8** and set the level at **Transmit** on the right so that the ALC only just begins to move. Then test **Stop (ESC)** and closing the browser while transmitting: the radio has to switch to receive.

In DATA-L the real frequency (mark) is lower than the one on the display by the value next to *Mark*, usually 2125 Hz.

### 7. DX cluster

Switch it on under **DX-Cluster**. The Austrian node is filled in already, any other one works too. If your callsign is already signed in there with another program, enter a variant such as `OE1ABC-2`. Leave the callsign empty and EasyRIG uses that of the club, or of the station if there is no club.

The **DX-Cluster** page shows the spots as a list or on a map. On the map countries that are not in your log yet are red, those that are missing on the band or in the mode blue, the others green. Modes are counted as CW, voice and digital. A point stands in the middle of the country. Zoom with + and − or with CTRL (COMMAND on a Mac) and the mouse wheel, then drag. A click on a point shows the spots, with a button to tune to each of them. Spots older than 15 minutes disappear; this can be changed in the settings under **DX-Cluster**.

**Spot** on this page and beside **Save** at the log announces a station yourself. Nothing goes out before you press **Send spot** in the window. At a club station the spot carries the callsign of the club; if EasyRIG is logged in to the cluster with another one, it refuses and says so. In the simulation nothing is ever sent.

The **xOTA** page fetches BOTA, POTA, TOTA and WWFF from the internet by itself. SOTA spots come from the DX cluster, so it has to be switched on for them.

**FreeDV:** the page **FREEDV** receives digital voice (RADE V2). It sets the usual frequency and DATA; the sound has to come from the same source as for FT8. If the page says how to tune, turn slowly until the field gets green; the signal has to be right to within 30 Hz. The callsign appears after some seconds. **SSB** lets you hear the signal itself. The first installation builds the decoder, which takes some minutes. To transmit, switch **Mic** on and hold **PTT** or the up arrow key, as in SSB. At first into the dummy load: **Auto-Level** finds the level by the ALC, that takes a few transmissions. When you let go, the end with your callsign still goes out for a moment. The highest power for FreeDV is set under **Transmit and safety**.

**JS8:** the page **DIGI-MODES** with the mode **JS8call** exchanges typed messages with weak signals, compatible with JS8Call. All five speeds (Slow, Normal, Fast, Turbo, Ultra) are read at the same time; the buttons at the top left choose the one for sending. The clock has to be right, as for FT8.

1. In the settings under **Transmit and safety** set *Maximum power* for **DIGI-MODES**. A long message is full power nearly without a pause, so 50 % or less.
2. Click on a station, write, press ENTER. Beside the field you see how long it will take. ESC stops at once. Umlauts and accents are written out (Ü becomes UE).
3. **Call CQ** calls everybody, **Who hears me?** sends one beacon. The buttons below ask the station for your report, its locator and so on.
4. **Answer automatically** and **Beacon** are off at first. They only work while you are logged in and have the page open, and switch off after an hour without input, when the band changes and with STOP. Mind the rules of your country for transmissions without an operator.

5. **Way:** if you hear a station badly, choose another one that passes your message on. *arrived* means that the station has confirmed it.
6. **Relay** (off at first) passes on messages of others and keeps what they leave here for somebody. They are handed out when **Answer automatically** is on, too. The same protections as in point 4 apply.
7. **Mailbox** shows what has been left for you with MSG and what is kept here for others. Below you leave a message with another station, or ask it whether it has something for you. Messages are only received while somebody has the page JS8 open.

Ultra is called *JS8 60* in JS8Call and is not known to older versions. The first installation builds the modem, which takes some minutes.

### 8. FT8, FT4, FT2

1. The clock of the computer has to be right to within a second. Raspberry Pi OS and the others take the time from the internet; `timedatectl` shows whether that works.
2. On the page **DIGI-MODES** choose the band and, on the left below the transceiver panel, the mode (FT8, FT4, FT2, JT9, JT65, FST4 or Q65; JS8call, PSK, RTTY, WSPR and FST4W are there as well). The page opens the mode you used last. EasyRIG sets the usual frequency and DATA-U. Decoding starts by itself.
3. At the radio the audio for DATA has to come from USB, as for WSJT-X. **Yaesu FTDX10, FTDX101:** RADIO SETTING, MODE PSK/DATA, DATA MOD SOURCE: REAR, REAR SELECT: USB.
4. Into a dummy load press **Tune** two or three times: **Auto-Level** finds the level at which the ALC stays below 5 % and keeps it for each band. If the radio does not tell its ALC, set the level by hand so that the ALC just begins to move.
5. A double click on a station starts the QSO. When it is complete, EasyRIG asks whether to log it.

A green tick beside a callsign (DIGI-MODES, DX cluster, xOTA) means that the station is in the log already: bright on this band and in this mode, pale only one of them. In DIGI-MODES only the mode counts: a station worked in SSB, CW or another digital mode gets no tick there, and pale means this mode on another band. On the page **Logbook**, **Map** shows the QSO atlas.

To hear what you send, switch on **Sidetone** in Computer Audio on the pages DIGI-MODES and SSTV. EasyRIG works these tones out itself, they do not come from the radio.

Transmitting ends by itself when nobody has the page open and after six minutes without any input. If the other station answers somebody else first, EasyRIG keeps calling it on a free spot nearby.

**JT9, JT65, FST4 and Q65** are operated in the same way, but a period mostly lasts 60 seconds, so a QSO takes about six minutes. For FST4 and Q65 the length of a period is chosen beside the mode, for Q65 also the distance of the tones from A (narrow, for short wave) to E (wide, for the microwave bands). Both stations need the same setting. The radio transmits for up to 110 seconds at a time: reduce the power, and the longest transmission time in the settings must not be shorter. Without any input transmitting stops after ten periods, but not before six minutes.

**WSPR and FST4W:** these are beacons, not QSOs. With little power the station sends callsign, locator and power, and in between it shows whoever has been heard. Choose **WSPR** or **FST4W** in the list on the page **DIGI-MODES**.

Choose the power and the share of sending (20 % is usual), then switch on **Send beacon**. EasyRIG sets the radio to this power for the transmission and back afterwards. The message tells the power, so it has to be right; an amplifier behind the radio is not taken into account. A WSPR transmission lasts 111 seconds, FST4W with 5 minutes needs 287 seconds and with it a longer longest transmission time in the settings.

The beacon only works while whoever has switched it on has this page open. It ends when nobody has touched the page for an hour and when the frequency is changed.

**Report to WSPRnet** is off at first. Switched on, EasyRIG sends every beacon heard to wsprnet.org together with your callsign and the locator of the station, where everybody can see it. **Who heard me?** opens the search there. What cannot be delivered is tried again for an hour.

**DXpeditions:** with **Hound** you call a Fox, with **SuperHound** a SuperFox. First set the frequency the DXpedition has announced, then double-click the Fox in the window with the decoded messages. EasyRIG calls above 1000 Hz, sends the report on the frequency of the Fox (with a SuperFox it stays where it is), stops after his RR73 and asks whether the QSO shall go into the log. With a SuperFox EasyRIG shows whether his signature is genuine. This needs the internet.

**Being the DXpedition:** with **Fox** you work up to five stations at the same time.

1. Choose the role **Fox**. EasyRIG goes to a frequency that DXpeditions often use. You can take another one, but not closer than 3 kHz to the usual FT8 frequencies, a Fox does not transmit there. Announce the frequency beforehand and respect the band plan.
2. **Signals** is the number of signals at once. They share the power, with 100 W 2 of them make sense.
3. **Enable Tx.** EasyRIG takes the callers in the order you have chosen. A double click on a caller takes him next.
4. A QSO goes into the log without asking as soon as its RR73 has been sent completely. Whoever does not answer three times makes room for the next one.

If nobody moves the mouse on the page for six minutes, transmitting stops. EasyRIG cannot transmit as a SuperFox.

### 9. Winlink

1. Create an account on <https://www.winlink.org/user> if you do not have one yet.
2. In the settings under **Winlink** enter callsign and Winlink password. Each user has his own mailbox. The **service codes** decide which stations are listed: `PUBLIC` is amateur radio, `SKKM` for example emergency radio in Austria. The locator of the station needs 6 characters.
3. On the page **WINLINK** write messages; they wait in the outbox. **Connect** sends them and fetches new ones.

The connection goes over the internet (Telnet) or over radio with VARA, ARDOP, a PACTOR modem or packet radio, see below. Administrators switch the modems on and off under **Modems**. The installer also downloads the program Pat for this, checked with its checksum.

**Several callsigns:** in the settings under **Winlink** choose **New profile** and enter callsign and password, for example of a relief organisation. Each profile has its own mailbox with inbox, outbox, drafts, folders, address book and own frequencies. At the top of the page **WINLINK** you switch between them; the number shows unread messages. The profile in use is also the callsign on the air. During a connection it cannot be changed.

**Station to call:** the button beside **Connect** opens the stations of Winlink as a list or a map. On short wave **Chance** is the estimated probability of reaching the station at this hour with the power from **Transmit and safety**, calculated by VOACAP, which Winlink Express uses as well. It knows the average of the month and assumes simple antennas; storms and flares of today it does not know. The star keeps a station as own frequency, **Save as own frequency** does the same with what you typed in; with a locator it gets a chance and a point on the map. The protections stay in force: outside of the amateur bands EasyRIG does not transmit.

In the simulation there are two choices: *Simulation* only has invented messages, *Telnet* connects to the real Winlink. For Macs with Apple silicon EasyRIG brings its own build of Pat, Rosetta is not needed.

#### Forms

1. An administrator opens **Forms** on the page **WINLINK** and presses **Load forms**, or does the same in the settings under **Modems**. This needs the internet once. The forms come from Winlink, the button also gets newer ones later. If winlink.org does not answer, EasyRIG takes a copy from GitHub, which may be older.
2. Search a form, fill it in and press **Submit** in it. EasyRIG shows the finished message with its attachment; check address and subject, then put it into the outbox. Date, callsign and position come from EasyRIG, the position is the middle of the locator.
3. For a received message with a form there are the buttons **Show form** and, if the form allows it, **Reply with form**.

Your own forms or those of a club are added as a ZIP file under **Modems**. Forms contain program code of others, so EasyRIG shows them in a closed frame without access to the network and to EasyRIG. Maps and other content from the internet inside of forms do not work because of that.

#### VARA HF and VARA FM

The modem is the free program xara, which the installer downloads and checks. It is an independent program that is compatible with VARA, not VARA itself; Wine is not needed. Winlink has neither approved nor forbidden it, and a new version of VARA could lock it out again. *So far tested between two of these modems without a radio, so begin with a dummy load and low power.*

1. Under **Audio and spectrum** the sound card of the transceiver has to be chosen, and CAT has to work. For FTDX10 and FTDX101 **REAR SELECT** of the mode DATA has to be on **USB**.
2. In the settings under **Modems** switch VARA HF or VARA FM on. Without a licence the modem only uses the slow levels, as VARA does. Switch on **I have a VARA licence** only if a licence was bought for your callsign.
3. Under **Transmit and safety** allow transmitting. The protections there apply here, too.
4. On the page **WINLINK** choose VARA HF or VARA FM and the station to call. The bandwidth comes with the station. If the channel is busy, EasyRIG waits and offers to call anyway.
5. Set the transmit level so that the ALC only just begins to move.

During the connection the modem has the sound card for itself, so the web page receives no sound. It shows the speed and how well the station is received (S/N).

#### ARDOP

The modem is the free program [ardopcf](https://github.com/pflarue/ardop). ARDOP is open and needs no licence, but it is slower than VARA, and fewer stations offer it. The installer builds the modem from the source that comes with EasyRIG, which takes a few seconds. *A first connection over a real radio has worked. Begin with low power all the same.*

1. As for VARA the sound card has to be chosen under **Audio and spectrum**, CAT has to work, and transmitting has to be allowed under **Transmit and safety**.
2. In the settings under **Modems** switch ARDOP on.
3. On the page **WINLINK** choose ARDOP and the station to call. 500 Hz is usual on short wave, 200 Hz helps with weak signals, 1000 and 2000 Hz are faster if the station offers them.
4. Set the transmit level so that the ALC only just begins to move. On the page **WINLINK** it is on the right under **Levels**, for VARA as well, and works during the connection, too.

#### PACTOR

For the modems of SCS: PTC-II, IIe, IIex, IIpro, IIusb, IIIusb, DR-7400, DR-7800 and DR-9400. *So far tested with an invented modem only, so begin with a dummy load and low power.*

1. Connect the modem to the computer, over USB or an RS-232 adapter, and with the cable of SCS to the transceiver. It has to key the transmitter over this cable (PTT). CAT stays with EasyRIG, not with the modem.
2. FTDX10 and FTDX101: if the cable is in the jack RTTY/DATA, there is nothing to change in the menu of the radio. EasyRIG sets **REAR SELECT** of the mode DATA to **DATA** for the connection and back to **USB** afterwards, also after an error or a power failure. If the modem is connected in another way, switch off **Modem is connected to the RTTY/DATA jack** under **Modems**.
3. In the settings under **Modems** choose model and port, then press **Check modem**. EasyRIG asks the modem for its name, finds the baud rate and transmits nothing. If it does not answer, **Terminal to the modem** shows what it says. This also works in the simulation. Switch PACTOR on and save.
4. Under **Transmit and safety** allow transmitting and set the power. The limits for bands, SWR and antenna there count for PACTOR, too.
   A modem can also be reached over the **network** (LAN, WLAN) or **Bluetooth**, chosen under **Port**. The PXdragon DR-9400 always uses port 3000, and **Check modem** shows its address while it is connected by USB. For Bluetooth, **Search for Bluetooth devices**, then **Connect**, and briefly press RESET at the PXdragon meanwhile; the computer with EasyRIG has to be within reach. The cable to the transceiver stays. If the connection to the modem breaks while transmitting, EasyRIG sets the radio to its lowest power until the modem answers again. Tested with a DR-9400. Older modems can use an adapter from Bluetooth to RS-232: its code is usually 1234, and it must be set to the same baud rate as the modem.
5. On the page **WINLINK** choose PACTOR and the station to call. The list comes from Winlink; the frequency is the centre of the channel. Listen whether it is free, then **Connect**. EasyRIG tunes the radio 1.5 kHz lower in DATA-U as soon as the station is chosen, and leaves it there after the connection.
6. Set the levels: **Modem levels** next to **Connect** shows the values of the modem. **FSK-Tune** and **PSK-Tune** transmit for at most 10 seconds on the frequency of the radio, best into a dummy load. The ALC should only just begin to move. **Save** keeps the values.

During the connection the page shows what the modem reports: the PACTOR level in use, the speed level and the speed, for example *PACTOR-3, speed level 4 of 6, 1,186 bit/s*. The speed is what this level carries without compression. The transmit power can be changed at any time, everything else of the radio cannot be changed from the web page. EasyRIG silences the modem at once if the SWR is too high, somebody turns the dial, the transmitter stays on for more than 12 seconds or nobody has the page open for 60 seconds. If the page says that the modem does not answer, switch it off by hand.

#### Packet radio

The modem is the program Direwolf, which the installer sets up. It uses the sound card of the radio, a TNC is not needed. *So far tested between two Direwolfs without a radio, so begin with a dummy load and low power.*

1. Under **Audio and spectrum** the sound card of the transceiver has to be chosen, and CAT has to work.
2. In the settings under **Modems** switch packet radio on. 1200 Bd is for FM on VHF and UHF, 300 Bd for SSB on short wave. Nearly all stations of Winlink work on 2 m and 70 cm, which FTDX10 and FTDX101 do not have.
3. Under **Transmit and safety** allow transmitting. The protections there apply to packet radio, too.
4. On the page **WINLINK** choose packet radio and the station to call, and enter digipeaters if you need them. If the station listens on another frequency, enter the shift, for example `-7600` kHz on 70 cm. The transceiver needs split for this.
5. The log shows how loud a station is received; about 50 is ideal. Set it with the output level of the radio for the sound card. Set the transmit level so that the signal does not sound distorted.

While a connection is running, Direwolf can also be reached from your network, over a port that changes each time. EasyRIG still decides whether anything is transmitted. Do not open such ports to the internet.

### 10. SYSTEM: load, updates, restart, terminal

Administrators find all of this in the settings under **SYSTEM**. The updates of the operating system also work without the browser: `sudo bash /opt/easyrig/install.sh --system-refresh` looks for them, `--system-upgrade` installs them. After powering off, the computer can only be switched on again on site. Before that EasyRIG asks whether to retract the antenna (Ultrabeam, SteppIR), turn the rotator to its parking position and switch the radio off. The computer waits until all of it is done, and stays on if something does not work.

**Save settings on this device** keeps the current settings under a name, for example “Home” and “At a friend’s”, and loads them again later. EasyRIG starts again then. Users, logbooks and Winlink messages stay unchanged.

**Export settings** saves the settings of the station, the club and all users in one file. Passwords and keys are left out unless you switch them on and confirm with your own password; then the file contains the accounts of all users as readable text, so keep it safe. Logbooks, Winlink messages and the certificate are not in it.

**Import settings** takes over such a file, for example after installing EasyRIG on another Raspberry Pi: set the first password there as usual, choose the file, check what is shown and confirm with your password. EasyRIG then restarts. Good to know:

- The callsign and password of the station owner ("admin" on older installations) and the settings for remote operation stay as they are on this computer.
- Transmitting is switched off. Check port, sound card and protection first, then allow it again under **Transmit and safety**.
- Whatever does not fit this computer (an unknown sound card, for example) stays as it is and is listed before you confirm.
- Users are added or changed, never deleted. If the file has no passwords, new users need one from you before they can log in.
- The settings from before are kept in `before-import.json` in the data folder of EasyRIG, with passwords, readable only for EasyRIG. You can import that file to go back.
- A file from a newer version is refused, so update EasyRIG first.

The terminal asks for the user name and password of the Linux system, not for those of EasyRIG. For root rights put `sudo` in front of a command. If the station can be reached from the internet, do that through a VPN only and use good passwords for both.

### Afterwards

| | |
|---|---|
| Update | in the browser under SYSTEM (EasyRIG and the operating system), or run `sudo bash /opt/easyrig/install.sh`; settings and logbook stay |
| Untested versions | `sudo bash /opt/easyrig/install.sh --testing` installs the newest one, and the same without the option goes back to the released version |
| Update from a private copy on GitHub | not needed for the public repository; for a private one store a GitHub token once that may only read its contents: `sudo bash /opt/easyrig/install.sh --token` |
| Install the files of a folder as they are | in that folder: `sudo bash install.sh --local` |
| Forgotten administrator password | `sudo bash /opt/easyrig/install.sh --reset-password` |
| Remove | `sudo bash /opt/easyrig/install.sh --uninstall`, with `--purge` the logbook too |
| Messages if something goes wrong | `journalctl -u easyrig` |
| Ports | `/etc/easyrig.conf`; if 443 is taken, EasyRIG uses 8443 |

If something does not work, **SYSTEM → Log file → Download log file** saves what EasyRIG has reported lately, and **Send log file by e-mail** sends it to an address of your choice (**Sending email** must be set up under SYSTEM for that). It contains callsigns and network addresses, but no passwords. If EasyRIG stops answering, it restarts itself after two minutes at most and notes where it was stuck.

### Address and name in the network

Under **SETTINGS > SYSTEM > Network and remote operation** you see the current IP address and choose between DHCP and a fixed address. So that nobody locks himself out, a new address is first tried for five minutes: log in at the new address as administrator and it stays. Otherwise the old setting returns by itself, also after a power failure. A fixed address should lie outside the range the router hands out by DHCP. This works with NetworkManager (Raspberry Pi OS since 2023, most desktops), systemd-networkd and netplan (Ubuntu Server), */etc/network/interfaces* (Debian) and dhcpcd (older Raspberry Pi OS), but not inside a container, which gets its address from outside. The name (hostname) can be changed there, too; afterwards the certificate has to be installed on your devices again.

### Remote operation

Access from outside the local network is switched off at first. An administrator switches it on in the settings under **SYSTEM > Network and remote operation**, and under **Users** chooses for everybody *local*, *remote* or *both*. There you can also enter the **address from outside**, for example from DynDNS or the VPN. **ABOUT** shows whether remote operation is on and under which addresses EasyRIG can be reached.

**Use a VPN** such as WireGuard or Tailscale. **Port forwarding is potentially unsafe:** it puts the station openly on the internet.

**If it has to be port forwarding**, for example at a club station, then like this:

1. When an administrator adds a user, EasyRIG offers the QR code right away, if the user is there with his phone. Otherwise everybody sets up the **second step** himself in the local network or over a VPN: SETTINGS > **Password**, scan the QR code with an app such as Google Authenticator, Microsoft Authenticator, 2FAS or Aegis, enter the code and keep the spare codes in a safe place.
2. An administrator switches on **Log in from the internet only with a verification code** under **SYSTEM > Network and remote operation**. Below that you see who has no second step yet. He gets a **Setup code** under **Users > Edit**, which counts once, or the **QR code by email** if a mail server is set up. Do not send either together with the password: whoever can read the mailbox has the key, too.
3. Only forward **one port** to the HTTPS port of EasyRIG (443 by itself), never SSH (22). A high number outside, such as 48443, keeps away many automatic attempts, but is no protection by itself, and then certificates from Let's Encrypt need port 80 as well.
4. Try it with a phone in the mobile network, not in the WLAN of the station: a code has to be asked for. If not, the router hides where somebody comes from. Then switch the port forwarding off again.
5. Long passwords, a user for everybody, and install the updates.

Whoever has no second step yet is asked at every login to set it up, wherever he comes from; **Later** puts it off.

With several stations give each one its own **Name of this station in the app**, in the same place as the rule. Otherwise the app shows the callsign and the name of the computer.

From the internet the code is asked for at every login. With **Do not ask again in this browser** that is after 7 days, otherwise as soon as the browser has been closed.

In the local network no code is ever asked for, so nobody can lock himself out for good. If a phone is lost, an administrator resets the second step under **Users > Edit**; the owner does it for himself in the local network. The codes depend on the time: the clocks of the phone and of the computer have to be right. The second step is not in an exported file of settings.

**With WireGuard every device needs an access of its own**, with its own key and its own address, also the computer and the phone of the same person. If two devices use the same configuration, they take the connection away from each other, and EasyRIG stands still on both. EasyRIG tells the administrator if two users have the same VPN address at the same time.

A VPN counts as remote, too. If the router gives VPN devices addresses of the home network, they look local to EasyRIG.

EasyRIG keeps colours, language, views, filters and equalizer for each user, so they are the same on every computer. Mic gain, compressor and volume are kept for each device as well, because they depend on microphone and loudspeaker; a new device begins with the values used last.

### Text commands

The callsign field also takes commands. They count after **Enter** and are not logged as a QSO:

| Type | What it does |
|---|---|
| 160, 80, 40 … 144, 432 | change to this band |
| 14234.4, 1843, 144300 | to this frequency in kHz |
| CW, SSB, USB, LSB, AM, FM | change the mode; SSB takes the usual sideband |
| MIC, NOMIC | microphone in Computer audio on or off |
| SYNCALL | send missing QSOs to all services under Third Party Integration (after a question) and fetch confirmations |
| GETLOTW | fetch new confirmations from LoTW |
| TEXT | show this list |
| ABOUT, SET | open ABOUT or the settings |
| EASYRIG | switch on the test mode |

### Test mode

Type **easyrig** into the callsign field and press **Enter**. From then on you can try out or show everything with your real radio: nothing is transmitted, logged, uploaded or spotted, transmitting is only simulated. Reception, tuning, rotor and antenna are real. A striped bar shows this on all pages; **End test mode** there ends it, and the test QSOs disappear. The test mode is only for the user who switched it on. Going on the air with Winlink is not possible meanwhile.

### Try it without a radio

On a Mac or Linux with Python 3.9 or newer:

```sh
git clone https://github.com/AlpineRadioWaves/EasyRIG.git
cd EasyRIG
./simulation.sh
```

Then open <https://localhost:8443>. The code is shown in the terminal. New versions come with one click in the settings under **SYSTEM**, if the folder was fetched with `git clone`.

---

## Deutsch

**Noch nie mit Linux gearbeitet?** Dann nimm die bebilderte Anleitung für Anfänger als PDF: **[Deutsch](docs/EasyRIG-Installation-DE.pdf)** · **[Englisch](docs/EasyRIG-Installation-EN.pdf)**

**Schon installiert?** Die Bedienungsanleitung erklärt alle Seiten: **[Deutsch](docs/EasyRIG-Bedienung-DE.pdf)** · **[Englisch](docs/EasyRIG-Manual-EN.pdf)**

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

Am Pi genügt eine Zeile:

```sh
curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash
```

Die erste Installation dauert einige Minuten, weil Hamlib und einige Modems gebaut werden. Am Ende zeigt das Script die Adresse und einen **sechsstelligen Code**.

Alle Modems und Programme für die digitalen Betriebsarten werden gleich mit installiert: FT8 und seine Verwandten, WSPR, JS8call, FreeDV, SuperFox, Pat, VARA, ARDOP und Packet Radio. Das Script prüft jedes, versucht Fehlendes noch zweimal und zeigt am Ende eine Liste. Fehlt dort noch etwas, etwa weil das Internet weg war, hilft noch einmal `sudo bash /opt/easyrig/install.sh`; das holt nur das Fehlende nach.

### 3. Erste Anmeldung

1. Die Adresse im Browser öffnen, meistens <https://easyrig.local>.
2. Der Browser warnt, weil EasyRIG das Zertifikat selbst ausstellt. Trotzdem zur Seite weitergehen.
3. Den Code, dein Rufzeichen und ein Passwort eingeben. Du wirst Administrator. Eine Klubstation legst du erst danach unter **Benutzer** an. Sind **Benutzer** eingeschaltet, ist das Rufzeichen der Benutzername für die Anmeldung. Installationen von vor Version 0.66 behalten den Namen **admin**, bis du ihn unter **Benutzer** mit **Bearbeiten** in dein Rufzeichen änderst.

### 4. Geräte verbinden

Alles **vor** der ersten Anmeldung per USB anstecken und einschalten. Ein Assistent führt dann durch die folgenden Schritte. Jeder lässt sich überspringen, und in den Einstellungen unter **Mein Account** kannst du den Assistenten neu starten. Alles steht auch in den Einstellungen:

1. **Station:** Rufzeichen, Locator und IARU-Region. Die Bewertung der Bänder unter Funkwetter braucht den Locator, die Warnung an den Bandgrenzen die Region.
2. **Transceiver:** Hersteller und Modell wählen und auf **Anschluss suchen** klicken. EasyRIG fragt nacheinander die freien USB-Anschlüsse ab, das kann bis zu zwei Minuten dauern. Ein Interface, das die PTT über einen seriellen Anschluss tastet, vorher abstecken. Wird nichts gefunden, Anschluss und Baudrate selbst wählen und auf **Speichern und verbinden** klicken.
3. **Rotor** und **Antenne:** nur, wenn vorhanden. **Anschluss suchen** geht auch hier, sobald der Transceiver eingerichtet ist: EasyRIG fragt nur nach Richtung oder Status, dabei bewegt sich nichts. Steuergeräte, die nie antworten, bitte von Hand wählen. Mit einer Parkposition zeigt das Rotor-Panel ein Schild P, das dorthin dreht. Der **Anschlag** ist bei den meisten Rotoren 0°. Die **Überlappung** (oft 45°) nur eintragen, wenn der Rotor eine hat und das Steuergerät auf 450° eingestellt ist: EasyRIG dreht dann über Norden weiter, wenn das der kürzere Weg ist. Zum Kabel der Antenne siehe [Ultrabeam und SteppIR](#ultrabeam-und-steppir).
4. **Audio und Spektrum:** die Soundkarte wählen, und ein externes SDR, falls du eines hast.

**Yaesu FTDX10:** Ein USB-Kabel genügt. Den „Enhanced COM Port“ nehmen (meist der Eintrag mit `if00`), dazu die Baudrate, die im Gerät als CAT RATE eingestellt ist, und als Soundkarte „USB Audio CODEC“.

**Yaesu FTDX101, Menü des Geräts (FUNC):**

- OPERATION SETTING, GENERAL: CAT RATE **38400 bps** (wie in EasyRIG), CAT TIME OUT TIMER **100 msec**, CAT RTS **ON**.
- RADIO SETTING, MODE PSK/DATA: DATA MOD SOURCE **REAR**, REAR SELECT **USB**, RPORT GAIN **10** (**5**, falls die ALC noch ausschlägt). Höhere Werte übersteuern den Sender. EasyRIG zeigt diesen Wert auf der Seite FT8 / FT4 / FT2 unter den Pegeln, dort lässt er sich auch ändern.
- RPTT SELECT bleibt in allen Betriebsarten auf **DAKY**, denn EasyRIG schaltet über CAT auf Senden. Mit RTS oder DTR könnte das Gerät schon beim Öffnen des Anschlusses senden.
- MODE AM und MODE FM, falls verwendet: MOD SOURCE **REAR**, REAR SELECT **USB**. In SSB schaltet EasyRIG die Tonquelle selbst um.
- Für das Spektrum über das SCU-LAN10 ist am Gerät nichts einzustellen.

**Gerät ein- und ausschalten:** Der kleine Schalter in der obersten Zeile macht das bei FTDX10, FTDX101, FT-710, FT-991, FT-891, IC-7300, IC-7610 und IC-9700, wenn sie mit ihrem eigenen USB-Kabel verbunden sind. Das Netzteil muss eingeschaltet bleiben. Bitte einmal ausprobieren, solange jemand beim Gerät ist: ausschalten, warten, bis „ausgeschaltet“ dasteht, und wieder einschalten. Das dauert bis zu 40 Sekunden.

#### Ultrabeam und SteppIR

- **Ultrabeam, alter Controller:** normales 9-poliges serielles Kabel mit allen Adern und USB-RS-232-Adapter, an der RS-232-Buchse für Funkgerät oder PC, nicht am Anschluss für Firmware-Upgrades. Adapter und Kabel müssen DTR (Pin 4) führen.
- **Ultrabeam RCU-06:** Ein USB-Kabel genügt. EasyRIG erkennt den Controller und seine Grenzen.
- **SteppIR SDA 100 und SDA 2000:** Buchse **Data Out**, USB-RS-232-Adapter und ein Kabel mit drei Adern. ⚠️ **Nur Pin 2, 3 und 5 verbinden**, 2 und 3 gekreuzt. Andere Pins können Spannung führen, ein voll belegtes Kabel kann Schaden anrichten. Beim SDA 2000 darf der Funkgerätetyp nicht auf OFF stehen. Die Baudrate findet EasyRIG selbst, und AUTOTRACK schaltet es beim Einstellen einer Frequenz ein. Ein Funkgerät an **Data In** würde die Antenne ebenfalls bewegen, daher nur eines von beiden verwenden.

Das Panel zeigt die Frequenz der Antenne. Nach **Einfahren** steht dort `--.---`, EasyRIG sendet dann auf den Bändern der Antenne nicht und folgt dem Transceiver nicht, bis du auf **Fahren auf** klickst. Fährst du die Elemente im Menü des Controllers selbst ein, merkt EasyRIG das vermutlich nicht.

RCU-06 und SteppIR sind nach den veröffentlichten Beschreibungen gebaut und bisher nur mit nachgebildeten Controllern getestet. Rückmeldungen sind willkommen.

### 5. Nach Bedarf

- **Browserwarnung loswerden:** in SYSTEM unter **Zugriff, HTTPS** (ohne Administratorrechte: **Passwort**) auf **Zertifikat herunterladen** klicken und die Datei auf PC oder Handy als vertrauenswürdige Zertifizierungsstelle importieren.
- **Keine Warnung von außen: Zertifikate von Let's Encrypt.** In SYSTEM unter **Zugriff, HTTPS** einschalten: **Zertifikate von Let's Encrypt holen und erneuern**, und die Hostnamen eintragen, zum Beispiel die DynDNS-Adresse. Let's Encrypt prüft aus dem Internet, deshalb muss am Router dauerhaft entweder Port 443 auf den HTTPS-Port von EasyRIG zeigen oder Port 80 auf den HTTP-Port; einer von beiden reicht. Port 80 von EasyRIG beantwortet nur diese Prüfung und leitet auf HTTPS weiter. Auch für die öffentliche IP-Adresse gibt es ein Zertifikat. Es gilt nur sechs Tage, EasyRIG darf also nicht lange ausgeschaltet sein. Führt kein Hostname zur Adresse, fragt EasyRIG api.ipify.org danach. Für lokale Adressen wie 192.168.x.x und *easyrig.local* stellt keine öffentliche Stelle Zertifikate aus, dort bleibt das von EasyRIG.
- **Eigenes Zertifikat** von anderswo: an derselben Stelle das Zertifikat samt Zwischenzertifikaten und den privaten Schlüssel auswählen, oder eine .pfx-Datei, und **Zertifikat hochladen**. Es gilt sofort für die Namen, die darin stehen. EasyRIG erinnert zwei Wochen vor dem Ende. Die tägliche Sicherung enthält das Zertifikat nicht.
- **Yaesu SCU-LAN10** (FTDX10, FTDX101, FT-710) für das Spektrum: ACC-Buchse des Transceivers zum SCU-LAN10, das SCU-LAN10 ins Netzwerk, das USB-Kabel des Transceivers bleibt am Computer von EasyRIG. Dann unter **Audio und Spektrum** auswählen und Adresse und Zugangsdaten eintragen.
- **Spektrum des Yaesu FT-710 über USB:** dafür braucht es kein weiteres Gerät. Am Transceiver OPERATION SETTING > GENERAL > SCU-LAN10 auf ON stellen, aus- und einschalten und das USB-Kabel kurz abstecken. Dann unter **Audio und Spektrum** die Quelle **FT-710 (USB)** wählen. Nur ein Programm kann dieses Spektrum gleichzeitig lesen. Die Installation lädt dafür die Bibliothek des Herstellers des USB-Bausteins (FTDI).
- **SDRplay-Empfänger:** Der Hersteller will eine Lizenz bestätigt haben, deshalb ein eigener Schritt: `sudo bash /opt/easyrig/install.sh --sdrplay`
- **Klubstation:** mehrere Benutzer unter **Benutzer** einschalten und dort die Klubstation als Benutzer mit ihrem Rufzeichen anlegen, mit dem Häkchen **Klubstation**. Unter diesem Rufzeichen läuft das gemeinsame Logbuch. Ihr Passwort darf leer bleiben, dann kann sich niemand damit anmelden. Stattdessen kann auch der Besitzer selbst die Klubstation sein: bei ihm unter **Bearbeiten** einschalten. Höchstens ein Admin und ein Benutzer sind gleichzeitig angemeldet, nie zwei Admins; wer sich als Admin anmeldet, während schon einer da ist, wird gefragt, ob dieser abgemeldet werden soll. Mit dem Schalter **Zwei Anmeldungen gleichzeitig erlauben** legst du fest, ob das so bleibt oder ob immer nur einer an der Station sein darf. Dann zeigt die Anmeldeseite, solange die Station verwendet wird, nur diesen Hinweis und keine Felder. Mit **Bei Inaktivität abmelden** wird jeder abgemeldet, der 30 Minuten (einstellbar) nichts anklickt, nichts tippt, nicht sendet und kein QSO loggt; eine Minute vorher fragt EasyRIG nach. Die Anmeldeseite zeigt das Rufzeichen dessen, der sie gerade verwendet, aber nicht im offenen Internet. Für jeden Benutzer legst du Logbücher, Zugriff und die Bänder fest, auf denen er senden darf. Ein **QSL-Manager** arbeitet mit allen Logbüchern; ohne erlaubtes Band belegt er die Station nicht. Der erste Zugang aus der Einrichtung ist der **Besitzer**: Er hat immer alle Rechte und sieht auch alle Logbücher.

#### E-Mail für vergessene Passwörter

EINSTELLUNGEN > SYSTEM > E-Mail-Versand. Port und Verschlüsselung findet EasyRIG selbst. Der Benutzername ist die vollständige Adresse.

- **GMX:** Server `mail.gmx.net`. Im Webmail in den E-Mail-Einstellungen unter POP3/IMAP Abruf „POP3 und IMAP Zugriff erlauben“ einschalten, sonst lehnt GMX auch das richtige Passwort ab. Mit Zwei-Faktor-Anmeldung ist zusätzlich ein anwendungsspezifisches Passwort nötig.
- **Gmail:** Server `smtp.gmail.com`. Das normale Google-Passwort geht nicht. Bestätigung in zwei Schritten einschalten, unter `myaccount.google.com/apppasswords` ein App-Passwort erstellen und dieses eintragen.

### 6. Senden

Senden ist zunächst gesperrt. Beim allerersten Mal eine **Dummyload** anschließen und beim Gerät bleiben:

1. Unter **Station** die IARU-Region wählen.
2. Am Funkgerät selbst die Sendezeitbegrenzung (TOT) einstellen. Sie wirkt auch, wenn der Computer ausfällt, und ist Pflicht, wenn du die Begrenzung in EasyRIG abschaltest (*Längste Sendezeit* 0).
3. Unter **Station > Senden und Schutz** das Senden erlauben, *Höchste Sendeleistung* bei jeder Betriebsart auf 10 % stellen und nur Bänder einschalten, für die eine Antenne da ist.
4. Auf der Seite **PHONIE** bei **Computer Audio** den Schalter **Mic** einschalten, sprechen und **Mic-Gain** so einstellen, dass die Aussteuerungsanzeige daneben grün bleibt, dann **PTT** oder die Pfeiltaste nach oben gedrückt halten und Leistung, ALC und SWR beobachten.
5. Während des Sendens das Netzwerkkabel am PC ziehen: Das Gerät muss nach etwa einer Sekunde auf Empfang gehen.

**Spektrum:** Unter EINSTELLUNGEN, **Audio und Spektrum** wählst du, woher es kommt. Icom-Geräte mit eigenem Spektrum (zum Beispiel IC-7300, IC-7610, IC-705, IC-9700) schicken es über das USB-Kabel: 115200 Baud wählen und im Menü des Geräts *CI-V USB Port* auf *Unlink from [REMOTE]* und *CI-V USB Baud Rate* auf 115200 oder Auto stellen.

**Sicherung:** EasyRIG sichert einmal am Tag am Computer selbst, die letzten 7 Tage bleiben. Steckt ein USB-Stick, kommt eine zusätzliche Kopie in den Ordner *EasyRIG-Backup*. Damit richtest du nach einem Defekt der Speicherkarte alles neu ein: EasyRIG installieren, unter EINSTELLUNGEN, SYSTEM, Backup die Datei *easyrig-settings.json* importieren, im LOGBUCH die *.adi*-Datei importieren und die Passwörter der Dienste neu eintragen, denn die stehen nicht auf dem Stick.

**Equalizer:** Das Symbol **EQ** bei **Computer Audio** öffnet ihn. Am besten zuerst eine Probe aufnehmen und beim Anhören einstellen, dabei wird nichts gesendet. Danach beim Senden auf die Dummyload die ALC noch einmal prüfen, angehobene Bänder machen das Signal lauter.

**Yaesu FTDX10:** In SSB schaltet EasyRIG die Tonquelle beim Senden selbst um. **RPORT GAIN SSB** in den Einstellungen unter **Transceiver** so einstellen, dass die ALC nur leicht ausschlägt.

**Yaesu FTDX101:** wie beim FTDX10. EasyRIG schaltet die Empfänger MAIN und SUB ein und aus. Sind beide ein, auch bei Split, hörst du links MAIN und rechts SUB.

**Andere Geräte mit zwei Empfängern** (IC-7610, TS-990S ...): Die Soundkarte muss MAIN auf dem linken und SUB auf dem rechten Kanal liefern, das ist meist ab Werk so. Bleibt die rechte Seite stumm, schalte am Gerät den zweiten Empfänger (Dualwatch) ein.

#### Ein Net leiten

1. Im Tab PHONIE von **QSO** auf **NET** umschalten, dem Net einen Namen geben und **Net starten**.
2. Das Rufzeichen jeder Station eintippen, die sich meldet, und Enter drücken. Name und Ort kommen aus dem Log oder dem Callbook.
3. Im großen Feld steht, wer dran ist. **Fertig, nächste Station** geht weiter, **Später** stellt eine Station ans Ende der Runde. Ein Klick auf ein Rufzeichen ruft diese Station sofort auf.
4. **Nächste Runde** beginnt wieder mit allen. Das Zeichen mit der Tür meldet eine Station ab, ins Log kommt sie trotzdem.
5. **Net beenden** schreibt jede Station einmal ins Log, mit der Zeit der Anmeldung und dem Namen des Net in der Bemerkung.

#### CW

EasyRIG tastet das Funkgerät wie eine Morsetaste, über die Leitung DTR oder RTS an einem seriellen Anschluss. Dieser darf nicht der für CAT sein. Für den ersten Test bleibt die **Dummyload** angeschlossen:

1. **Yaesu FTDX10, FTDX101:** Ein weiteres Kabel ist nicht nötig, das USB-Kabel hat einen zweiten Anschluss. Im CW-Menü des Geräts **PC KEYING** auf DTR stellen.
2. In den Einstellungen unter **Senden und Schutz** bei **CW-Tastung** den „Standard COM Port“ wählen (meist der Eintrag mit `if01`) und dieselbe Leitung. Steht das Gerät auf CW, auf der Seite **CW** auf **Tastung verbinden** klicken; EasyRIG stellt dafür kurz auf eine andere Betriebsart um.
3. Die Seite **CW** öffnen, das Gerät schaltet selbst auf CW. Einen Text eingeben und auf **Senden** klicken. Danach **Stopp (ESC)** testen und während des Sendens den Browser schließen: Das Gerät muss auf Empfang gehen.

**Mitlesen:** Das Feld **Empfang** zeigt den Text des stärksten Signals. Die Skala zeigt, ob das Signal höher oder tiefer liegt als die Tonhöhe des Geräts; **Nachstimmen** stellt das Funkgerät genau darauf ein, mit **Automatisch nachstimmen** geschieht das von selbst, sobald das Signal lesbar ist. Nach eigenem Senden ruht die Automatik, bis du eine andere Frequenz wählst, damit du nicht von der Frequenz wegläufst, auf der die Gegenstation hört. Ein Klick in den Wasserfall liest ein anderes Signal, **Stärkstes Signal** geht zurück. Der Decoder braucht ein paar Sekunden, bis er das Tempo kennt. Ein Klick auf ein Rufzeichen übernimmt es ins Log-Fenster.

**Von Hand geben:** Auf der Seite **CW** bei **Tasten ← →** *Paddle* (Iambic A oder B) oder *Handtaste* wählen. Den Mithörton hörst du sofort, das Funkgerät folgt etwas später (ein Puffer von 0,05 Sekunden im eigenen Netz und 0,15 von außen, bei schlechter Verbindung mehr), damit das Netz deinen Rhythmus nicht verzerrt. Zuerst mit **Üben** ausprobieren. Bricht die Verbindung bei gedrückter Taste ab, geht die Taste in weniger als einer halben Sekunde hoch.

Beim Öffnen des Anschlusses kann das Gerät in CW einen kurzen Impuls senden, deshalb öffnet EasyRIG ihn nur in anderen Betriebsarten und hält ihn dann offen. BK-IN OFF am Gerät verhindert das Senden über USB **nicht**; zum Üben ohne Signal gibt es den Schalter **Üben**. Geräte mit nur einem USB-Anschluss für CAT und Tastung (etwa der IC-7300) werden für CW noch nicht unterstützt, außer mit einem eigenen Interface für die Tastung.

#### PSK

PSK31 und seine Verwandten gehen ebenfalls über die Soundkarte, ein weiteres Kabel ist nicht nötig. Zu finden sind sie vor allem bei 14.070, 7.040 und 3.580 MHz (Anzeige des Geräts, Data-Betrieb im oberen Seitenband).

1. In den Einstellungen unter **Senden und Schutz** die *Höchste Sendeleistung* für **DIGI-MODES** festlegen, höchstens 50 %, besser weniger.
2. Die Seite **DIGI-MODES** öffnen und links unter dem Transceiver-Feld **PSK** wählen, das Gerät schaltet selbst auf DATA-U und auf die PSK-Frequenz des Bandes. Nach einigen Sekunden stehen unter *Alle Signale* alle, die zu hören sind; ein Klick auf eine Zeile stellt darauf ein. PSK31 heißt hier BPSK31, das ist die übliche Art.
3. Mit angeschlossener **Dummyload** auf **F1** drücken und eine Weile senden lassen: **Auto-Level** findet den Pegel, bei dem die ALC unter 5 % bleibt, und merkt ihn sich für jedes Band. Ohne Auto-Level rechts den Pegel bei **Senden** so weit zurücknehmen, dass sich die ALC **gar nicht bewegt**. Mit zu viel Pegel wird PSK breit und stört andere. Den Kompressor am Gerät für Data-Betrieb ausschalten. Danach **Stopp (ESC)** testen und während des Sendens den Browser schließen.

#### LoTW

1. In TQSL am Computer den Tab **Callsign Certificates** (Rufzeichen-Zertifikate) öffnen, das eigene Rufzeichen markieren und das Zertifikat als `.p12`-Datei speichern. Ein Passwort dafür ist freiwillig.
2. In EasyRIG unter **EINSTELLUNGEN > Mein Account > Third Party Integration > LoTW** diese Datei wählen. Sie bleibt auf dem Gerät und ist nicht in der Sicherung enthalten, das Original also aufheben.
3. Das Senden nur einschalten, wenn nicht schon Wavelog oder ein anderes Programm an LoTW sendet.

**QRZ.com Logbook:** Unter **Third Party Integration > QRZ.com Logbook** das Rufzeichen und den API-Schlüssel eintragen. Der Schlüssel steht auf logbook.qrz.com unter Settings beim Logbuch; QRZ.com nimmt ihn nur mit einem Abo ab der Stufe XML an. Er gilt wie ein Passwort.
4. Für die Bestätigungen Benutzername und Passwort des LoTW-Zugangs eintragen, speichern und **Bestätigungen jetzt holen** drücken. Danach geschieht das einmal am Tag von selbst.

TQSL wird mit EasyRIG installiert, sein Fenster braucht man nicht.

#### Awards

Der Tab **AWARDS** rechnet aus deinem Logbuch. Für Bestätigungen, Staaten, Zonen und DOKs einmal eine vollständige ADIF-Datei unter **LOGBUCH > Import / Export** importieren, zum Beispiel einen Export aus Wavelog. Vorhandene QSOs werden ergänzt und nicht doppelt eingetragen. Der Bericht von LoTW (lotwreport.adi) lässt sich genauso importieren. Von Hand geht es mit dem Stift bei einem QSO unter **Für Awards**.

#### SSTV

1. In den Einstellungen unter **Senden und Schutz** die *Höchste Sendeleistung* für **SSTV** festlegen. Ein Bild ist bis zu zwei Minuten lang volle Leistung, 50 % passen für die meisten Geräte.
2. Die Seite **SSTV** öffnen. Das Gerät schaltet auf DATA und auf die Bildfrequenz des Bandes, auf 20 m ist das 14230 kHz. Bilder beginnen von selbst. Die Zeile **Abstimmung** zeigt, wie weit man neben der Frequenz ist, **Einstellen** korrigiert es, auch mitten im Bild. Betriebsart und Ablage werden auch ohne den Anfang erkannt; bei sehr schwachen Signalen die Betriebsart wählen und auf **Jetzt beginnen** drücken.
3. Mit angeschlossener **Dummyload** ein Bild in Robot 36 senden und **Stopp (ESC)** testen.

Mit dem Schalter *Auch ohne offenen Browser empfangen* sammelt EasyRIG Bilder, solange das Gerät auf einer Bildfrequenz steht, auch auf 145,800 MHz für die Raumstation.

#### RTTY

EasyRIG sendet RTTY mit zwei Tönen über die Soundkarte, wie FT8. Ein weiteres Kabel ist also nicht nötig:

1. In den Einstellungen unter **Senden und Schutz** die *Höchste Sendeleistung* für **DIGI-MODES** festlegen. Bei RTTY sendet das Gerät ununterbrochen mit voller Leistung; 50 % passen für die meisten Geräte. Der Leistungsregler geht in DIGI-MODES nur bis dorthin; auf einer anderen Seite gilt wieder deine vorige Einstellung.
2. Die Seite **DIGI-MODES** öffnen und links unter dem Transceiver-Feld **RTTY** wählen, das Gerät schaltet selbst auf DATA-L und in den RTTY-Bereich des Bandes. Im Wasserfall auf ein Signal klicken. Passt es, zeigt das Abstimmkreuz zwei Linien im rechten Winkel. Kommt trotzdem nur Unsinn, zuerst **Reverse** und dann eine andere Shift versuchen.
3. Mit angeschlossener **Dummyload** auf **F8** drücken und rechts den Pegel bei **Senden** so einstellen, dass die ALC gerade erst ausschlägt. Danach **Stopp (ESC)** testen und während des Sendens den Browser schließen: Das Gerät muss auf Empfang gehen.

In DATA-L liegt die wirkliche Frequenz (Mark) um den Wert neben *Mark* tiefer als die Anzeige, üblich sind 2125 Hz.

### 7. DX-Cluster

Unter **DX-Cluster** einschalten. Der Knoten des ÖVSV ist schon eingetragen, jeder andere geht auch. Ist dein Rufzeichen dort schon mit einem anderen Programm angemeldet, trage eine Variante wie `OE1ABC-2` ein. Bleibt das Rufzeichen leer, nimmt EasyRIG das der Klubstation, ohne Klubstation das der Station.

Die Seite **DX-Cluster** zeigt die Spots als Liste oder auf einer Karte. Auf der Karte sind Länder, die noch nicht in deinem Log stehen, rot, solche, die auf dem Band oder in der Betriebsart fehlen, blau, die übrigen grün. Gezählt wird nach CW, Sprache und Digital. Ein Punkt steht in der Mitte des Landes. Zoomen mit + und − oder mit STRG (am Mac COMMAND) und dem Mausrad, dann ziehen. Ein Klick auf einen Punkt zeigt die Spots, mit einer Taste zum Einstellen. Spots, die älter als 15 Minuten sind, verschwinden; das lässt sich in den Einstellungen unter **DX-Cluster** ändern.

Mit **Spotten** auf dieser Seite und neben **Speichern** beim Log meldest du selbst eine Station. Gesendet wird erst, wenn du im Fenster auf **Spot senden** klickst. An einer Klubstation geht der Spot unter deren Rufzeichen hinaus; ist EasyRIG am Cluster mit einem anderen angemeldet, lehnt es ab und sagt das. In der Simulation wird nie etwas gesendet.

Die Seite **xOTA** holt BOTA, POTA, TOTA und WWFF selbst aus dem Internet. SOTA-Spots kommen aus dem DX-Cluster, dafür muss er eingeschaltet sein.

**FreeDV:** Die Seite **FREEDV** empfängt digitale Sprache (RADE V2). Sie stellt die übliche Frequenz und DATA ein; der Ton kommt von derselben Quelle wie bei FT8. Steht dort „höher“ oder „tiefer drehen“, langsam nachstimmen, bis das Feld grün wird; das Signal muss auf 30 Hz genau stimmen. Das Rufzeichen erscheint nach einigen Sekunden. Mit **SSB** hörst du das Signal selbst. Bei der ersten Installation wird der Decoder gebaut, das dauert ein paar Minuten. Zum Senden **Mic** einschalten und wie in SSB **PTT** oder die Pfeiltaste nach oben halten. Zuerst an der Dummyload: **Auto-Level** findet den Pegel anhand der ALC, das braucht ein paar Aussendungen. Nach dem Loslassen geht noch kurz der Schluss mit deinem Rufzeichen hinaus. Die höchste Leistung für FreeDV steht unter **Senden und Schutz**.

**JS8:** Auf der Seite **DIGI-MODES** mit der Betriebsart **JS8call** tauschst du getippte Nachrichten mit schwachen Signalen aus, passend zu JS8Call. Gelesen werden alle fünf Geschwindigkeiten (Slow, Normal, Fast, Turbo, Ultra) gleichzeitig; die Knöpfe links oben bestimmen, womit du sendest. Die Uhr muss stimmen wie bei FT8.

1. In den Einstellungen unter **Senden und Schutz** die *Höchste Sendeleistung* für **DIGI-MODES** festlegen. Eine lange Nachricht ist fast ohne Pause volle Leistung, also 50 % oder weniger.
2. Station anklicken, schreiben, ENTER. Neben dem Feld steht, wie lange es dauert. ESC stoppt sofort. Umlaute werden ausgeschrieben (Ü wird UE).
3. **CQ rufen** ruft alle, **Wer hört mich?** sendet eine Bake. Die Knöpfe darunter fragen die Station nach deinem Rapport, ihrem Locator und so weiter.
4. **Automatisch antworten** und **Bake** sind anfangs aus. Sie arbeiten nur, solange du angemeldet bist und die Seite offen hast, und schalten sich nach einer Stunde ohne Eingabe, beim Bandwechsel und mit STOP ab. Beachte die Vorschriften deines Landes für Aussendungen ohne Funker am Gerät.

5. **Weg:** Hörst du eine Station schlecht, wählst du eine andere, die deine Nachricht weitergibt. *angekommen* heißt, dass die Station sie bestätigt hat.
6. **Weiterleiten** (anfangs aus) gibt Nachrichten anderer weiter und hebt auf, was sie hier für jemanden hinterlegen. Herausgegeben wird es, wenn auch **Automatisch antworten** ein ist. Es gelten dieselben Schutzfunktionen wie bei Punkt 4.
7. **Briefkasten** zeigt, was dir jemand mit MSG geschickt hat und was hier für andere liegt. Darunter hinterlegst du eine Nachricht bei einer anderen Station oder fragst sie, ob sie etwas für dich hat. Empfangen wird nur, solange jemand die Seite JS8 offen hat.

Ultra heißt in JS8Call *JS8 60* und ist älteren Versionen nicht bekannt. Bei der ersten Installation wird das Modem gebaut, das dauert ein paar Minuten.

### 8. FT8, FT4, FT2

1. Die Uhr des Computers muss auf eine Sekunde genau gehen. Raspberry Pi OS und die anderen holen sich die Zeit aus dem Internet; `timedatectl` zeigt, ob das klappt.
2. Auf der Seite **DIGI-MODES** das Band und links unter dem Transceiver-Feld die Betriebsart wählen (FT8, FT4, FT2, JT9, JT65, FST4 oder Q65; auch JS8call, PSK, RTTY, WSPR und FST4W sind dort). Die Seite öffnet die zuletzt verwendete Betriebsart. EasyRIG stellt die übliche Frequenz und DATA-U ein. Das Dekodieren beginnt von selbst.
3. Am Funkgerät muss der Ton für DATA von USB kommen, wie bei WSJT-X. **Yaesu FTDX10, FTDX101:** RADIO SETTING, MODE PSK/DATA, DATA MOD SOURCE: REAR, REAR SELECT: USB.
4. An der Dummyload zwei- oder dreimal auf **Abstimmen** drücken: **Auto-Level** findet den Pegel, bei dem die ALC unter 5 % bleibt, und merkt ihn sich für jedes Band. Meldet das Gerät seine ALC nicht, den Pegel von Hand so einstellen, dass die ALC gerade erst ausschlägt.
5. Ein Doppelklick auf eine Station startet das QSO. Ist es fertig, fragt EasyRIG, ob es ins Log soll.

Ein grüner Haken neben dem Rufzeichen (DIGI-MODES, DX-Cluster, xOTA) heißt: schon im Log. Kräftig gilt für dieses Band und diese Betriebsart, blass nur für eines von beiden. In DIGI-MODES zählt nur die Betriebsart: Wer nur in SSB, CW oder einer anderen digitalen Betriebsart im Log steht, bekommt dort keinen Haken, und blass heißt: diese Betriebsart auf einem anderen Band. Im **Logbuch** zeigt **Karte** den QSO-Atlas.

Wer hören will, was er sendet, schaltet auf den Seiten DIGI-MODES und SSTV bei Computer Audio den **Mithörton** ein. Die Töne errechnet EasyRIG selbst, sie kommen nicht vom Funkgerät.

Das Senden endet von selbst, wenn niemand mehr die Seite offen hat und nach sechs Minuten ohne Eingabe. Nimmt die Gegenstation zuerst jemand anderen dran, ruft EasyRIG sie auf einer freien Stelle daneben weiter.

**JT9, JT65, FST4 und Q65** bedienst du genauso, ein Durchgang dauert aber meist 60 Sekunden und ein QSO daher rund sechs Minuten. Bei FST4 und Q65 wählst du neben der Betriebsart die Länge eines Durchgangs, bei Q65 auch den Abstand der Töne von A (schmal, für Kurzwelle) bis E (breit, für die Mikrowellenbänder). Beide Stationen brauchen dieselbe Einstellung. Das Funkgerät sendet bis zu 110 Sekunden am Stück: Leistung verringern, und die längste Sendezeit in den Einstellungen darf nicht kürzer sein. Ohne Eingabe endet das Senden nach zehn Durchgängen, frühestens nach sechs Minuten.

**WSPR und FST4W:** Das sind Baken, keine QSOs. Mit wenig Leistung sendet die Station Rufzeichen, Locator und Leistung, dazwischen zeigt sie, wer zu hören war. Auf der Seite **DIGI-MODES** in der Liste **WSPR** oder **FST4W** wählen.

Leistung und Anteil der Aussendungen wählen (üblich sind 20 %), dann **Bake senden** einschalten. EasyRIG stellt das Funkgerät für die Aussendung auf diese Leistung und danach wieder zurück. Die Leistung steht in der Meldung und muss daher stimmen; eine Endstufe hinter dem Gerät wird nicht berücksichtigt. Eine WSPR-Aussendung dauert 111 Sekunden, FST4W mit 5 Minuten braucht 287 Sekunden und dafür eine längere längste Sendezeit in den Einstellungen.

Die Bake arbeitet nur, solange derjenige, der sie eingeschaltet hat, diese Seite offen hat. Sie endet, wenn eine Stunde lang niemand etwas auf der Seite bewegt hat und wenn die Frequenz verstellt wird.

**An WSPRnet melden** ist anfangs aus. Eingeschaltet schickt EasyRIG jede gehörte Bake zusammen mit deinem Rufzeichen und dem Locator der Station an wsprnet.org, wo es jeder sehen kann. **Wer hat mich gehört?** öffnet die Suche dort. Was sich nicht zustellen lässt, wird eine Stunde lang noch einmal versucht.

**DXpeditionen:** Mit **Hound** rufst du einen Fox, mit **SuperHound** einen SuperFox. Zuerst die Frequenz einstellen, die die DXpedition bekannt gibt, dann im Dekodierfenster auf den Fox doppelklicken. EasyRIG ruft über 1000 Hz, sendet den Rapport auf der Frequenz des Fox (beim SuperFox bleibt es, wo es ist), hört nach seinem RR73 auf und fragt, ob das QSO ins Log soll. Beim SuperFox zeigt EasyRIG, ob seine Signatur echt ist. Dafür ist Internet nötig.

**Selbst DXpedition sein:** Mit **Fox** arbeitest du bis zu fünf Stationen gleichzeitig.

1. Rolle **Fox** wählen. EasyRIG wechselt auf eine Frequenz, die DXpeditionen oft verwenden. Du kannst auch eine andere nehmen, aber nicht näher als 3 kHz an den üblichen FT8-Frequenzen, dort sendet ein Fox nicht. Gib die Frequenz vorher bekannt und beachte den Bandplan.
2. **Plätze** ist die Zahl der gleichzeitigen Signale. Sie teilen sich die Leistung, mit 100 W sind 2 sinnvoll.
3. **Senden ein.** EasyRIG nimmt die Anrufer nach der gewählten Reihenfolge. Ein Doppelklick auf einen Anrufer nimmt ihn als Nächsten dran.
4. Ein QSO kommt ohne Rückfrage ins Log, sobald sein RR73 ganz gesendet ist. Antwortet jemand dreimal nicht, kommt der Nächste dran.

Bewegt sechs Minuten lang niemand auf der Seite die Maus, hört das Senden auf. Als SuperFox kann EasyRIG nicht senden.

### 9. Winlink

1. Falls noch nicht vorhanden, auf <https://www.winlink.org/user> ein Konto anlegen.
2. In den Einstellungen unter **Winlink** Rufzeichen und Winlink-Passwort eintragen. Jeder Benutzer hat sein eigenes Postfach. Die **Service Codes** bestimmen, welche Stationen in der Liste stehen: `PUBLIC` ist Amateurfunk, `SKKM` zum Beispiel der Notfunk in Österreich. Der Locator der Station braucht 6 Stellen.
3. Auf der Seite **WINLINK** Nachrichten schreiben, sie warten im Postausgang. **Verbinden** sendet sie und holt neue.

Die Verbindung geht über das Internet (Telnet) oder über Funk mit VARA, ARDOP, einem PACTOR-Modem oder Packet Radio, siehe unten. Admins schalten die Modems unter **Modems** ein und aus. Das dafür nötige Programm Pat lädt die Installation mit und prüft es anhand der Prüfsumme.

**Mehrere Rufzeichen:** In den Einstellungen unter **Winlink** bei **Profil** auf **Neues Profil** stellen und Rufzeichen und Passwort eintragen, etwa das einer Hilfsorganisation. Jedes Profil hat sein eigenes Postfach mit Eingang, Ausgang, Entwürfen, Ordnern, Adressbuch und eigenen Frequenzen. Umgeschaltet wird oben auf der Seite **WINLINK**, die Zahl zeigt ungelesene Nachrichten. Das gewählte Profil ist auch das Rufzeichen auf dem Band. Während einer Verbindung lässt es sich nicht wechseln.

**Gegenstation:** Die Taste neben **Verbinden** öffnet die Stationen von Winlink als Liste oder Karte. Auf Kurzwelle ist **Chance** die geschätzte Wahrscheinlichkeit, die Station zu dieser Stunde mit der Leistung aus **Senden und Schutz** zu erreichen. Sie kommt von VOACAP, das auch Winlink Express verwendet. Es rechnet mit dem Monatsmittel und einfachen Antennen, Stürme und Flares von heute kennt es nicht. Der Stern merkt eine Station als eigene Frequenz, **Als eigene Frequenz speichern** macht das mit den eingetippten Angaben; mit Locator bekommt sie eine Chance und einen Punkt auf der Karte. Der Schutz gilt weiter: Außerhalb der Amateurfunkbänder sendet EasyRIG nicht.

In der Simulation gibt es zwei Möglichkeiten: *Simulation* kennt nur erfundene Nachrichten, *Telnet* verbindet mit dem echten Winlink. Für Macs mit Apple Silicon bringt EasyRIG eine eigene Übersetzung von Pat mit, Rosetta ist nicht nötig.

#### Formulare

1. Ein Admin öffnet auf der Seite **WINLINK** die **Formulare** und klickt auf **Formulare laden**, oder macht das in den Einstellungen unter **Modems**. Dafür ist einmal Internet nötig. Die Formulare kommen von Winlink, der Knopf holt später auch neuere. Antwortet winlink.org nicht, nimmt EasyRIG eine Kopie von GitHub, die älter sein kann.
2. Formular suchen, ausfüllen und darin auf **Submit** klicken. EasyRIG zeigt die fertige Nachricht samt Anhang; Adresse und Betreff prüfen, dann in den Postausgang legen. Datum, Rufzeichen und Position kommen von EasyRIG, die Position ist die Mitte des Locators.
3. Bei einer empfangenen Nachricht mit Formular gibt es die Knöpfe **Formular anzeigen** und, wenn das Formular es vorsieht, **Mit Formular antworten**.

Eigene Formulare oder die eines Vereins werden unter **Modems** als ZIP-Datei hinzugefügt. Formulare enthalten fremden Programmcode, daher zeigt EasyRIG sie in einem abgeschlossenen Rahmen ohne Zugriff auf das Netz und auf EasyRIG. Karten und andere Inhalte aus dem Internet funktionieren in Formularen deshalb nicht.

#### VARA HF und VARA FM

Das Modem ist das freie Programm xara, die Installation lädt und prüft es. Es ist ein eigenständiges Programm, das mit VARA kompatibel ist, nicht VARA selbst; Wine ist nicht nötig. Winlink hat es weder zugelassen noch verboten, und eine neue Version von VARA könnte es wieder aussperren. *Bisher nur zwischen zwei solchen Modems ohne Funkgerät getestet, also bitte mit Dummyload und kleiner Leistung beginnen.*

1. Unter **Audio und Spektrum** muss die Soundkarte des Transceivers gewählt sein, und CAT muss funktionieren. Bei FTDX10 und FTDX101 muss **REAR SELECT** der Betriebsart DATA auf **USB** stehen.
2. In den Einstellungen unter **Modems** VARA HF oder VARA FM einschalten. Ohne Lizenz verwendet das Modem wie VARA nur die langsamen Stufen. **Ich habe eine VARA-Lizenz** bitte nur einschalten, wenn für dein Rufzeichen eine Lizenz gekauft wurde.
3. Unter **Senden und Schutz** das Senden erlauben. Der Schutz dort gilt auch hier.
4. Auf der Seite **WINLINK** VARA HF oder VARA FM und die Gegenstation wählen. Die Bandbreite kommt mit der Station. Ist der Kanal belegt, wartet EasyRIG und bietet an, trotzdem zu rufen.
5. Den Sendepegel so einstellen, dass die ALC gerade erst anfängt auszuschlagen.

Während der Verbindung hat das Modem die Soundkarte für sich, die Webseite bekommt dann keinen Ton. Sie zeigt die Geschwindigkeit und wie gut die Station ankommt (S/N).

#### ARDOP

Das Modem ist das freie Programm [ardopcf](https://github.com/pflarue/ardop). ARDOP ist offen und braucht keine Lizenz, ist aber langsamer als VARA, und weniger Stationen bieten es an. Die Installation baut das Modem aus dem Quelltext, der mit EasyRIG kommt, das dauert ein paar Sekunden. *Eine erste Verbindung über ein echtes Funkgerät hat geklappt. Trotzdem bitte mit kleiner Leistung beginnen.*

1. Wie bei VARA muss unter **Audio und Spektrum** die Soundkarte gewählt sein, CAT muss funktionieren, und unter **Senden und Schutz** muss das Senden erlaubt sein.
2. In den Einstellungen unter **Modems** ARDOP einschalten.
3. Auf der Seite **WINLINK** ARDOP und die Gegenstation wählen. Auf Kurzwelle sind 500 Hz üblich, 200 Hz helfen bei schwachen Signalen, 1000 und 2000 Hz sind schneller, wenn die Station sie anbietet.
4. Den Sendepegel so einstellen, dass die ALC gerade erst anfängt auszuschlagen. Auf der Seite **WINLINK** steht er rechts unter **Pegel**, auch für VARA, und wirkt auch während der Verbindung.

#### PACTOR

Für die Modems von SCS: PTC-II, IIe, IIex, IIpro, IIusb, IIIusb, DR-7400, DR-7800 und DR-9400. *Bisher nur mit einem erfundenen Modem getestet, also bitte mit Dummyload und kleiner Leistung beginnen.*

1. Das Modem über USB oder einen RS-232-Adapter an den Rechner und mit dem Kabel von SCS an den Transceiver anschließen. Über dieses Kabel muss es auch den Sender tasten (PTT). CAT bleibt bei EasyRIG, nicht beim Modem.
2. FTDX10 und FTDX101: Steckt das Kabel in der Buchse RTTY/DATA, ist im Menü des Geräts nichts umzustellen. EasyRIG stellt **REAR SELECT** der Betriebsart DATA für die Verbindung auf **DATA** und danach zurück auf **USB**, auch nach einem Fehler oder Stromausfall. Ist das Modem anders angeschlossen, unter **Modems** den Schalter **Modem hängt an der Buchse RTTY/DATA** ausschalten.
3. In den Einstellungen unter **Modems** Modell und Anschluss wählen, dann **Modem prüfen** drücken. EasyRIG fragt das Modem nach seinem Namen, findet die Baudrate und sendet nichts. Antwortet es nicht, zeigt **Terminal zum Modem**, was es sagt. Das geht auch in der Simulation. PACTOR einschalten und speichern.
4. Unter **Senden und Schutz** das Senden erlauben und die Leistung einstellen. Die Grenzen für Bänder, SWR und Antenne gelten auch für PACTOR.
   Das Modem lässt sich auch über das **Netzwerk** (LAN, WLAN) oder **Bluetooth** erreichen, zu wählen unter **Anschluss**. Der PXdragon DR-9400 benutzt immer Port 3000, seine Adresse zeigt **Modem prüfen**, solange er über USB angeschlossen ist. Für Bluetooth **Bluetooth-Geräte suchen**, dann **Verbinden** und dabei am PXdragon kurz RESET drücken; der Rechner mit EasyRIG muss in Reichweite sein. Das Kabel zum Transceiver bleibt. Reißt die Verbindung zum Modem beim Senden ab, stellt EasyRIG das Gerät auf kleinste Leistung, bis das Modem wieder antwortet. Getestet mit einem DR-9400. Ältere Modems können einen Adapter von Bluetooth auf RS-232 benutzen: Der Code ist meistens 1234, und am Adapter muss dieselbe Baudrate eingestellt sein wie am Modem.
5. Auf der Seite **WINLINK** PACTOR und die Gegenstation wählen. Die Liste kommt von Winlink, die Frequenz ist die Mitte des Kanals. Hören, ob er frei ist, dann **Verbinden**. EasyRIG stellt das Gerät 1,5 kHz tiefer auf DATA-U, sobald die Station gewählt ist, und lässt es nach der Verbindung dort.
6. Die Pegel einstellen: **Modempegel** neben **Verbinden** zeigt die Werte des Modems. **FSK-Tune** und **PSK-Tune** senden höchstens 10 Sekunden auf der Frequenz des Transceivers, am besten an einer Dummyload. Die ALC soll gerade erst anfangen auszuschlagen. **Speichern** behält die Werte.

Während der Verbindung zeigt die Seite, was das Modem meldet: den verwendeten PACTOR-Level, die Geschwindigkeitsstufe und die Geschwindigkeit, zum Beispiel *PACTOR-3, Geschwindigkeitsstufe 4 von 6, 1.186 bit/s*. Die Geschwindigkeit ist das, was diese Stufe ohne Komprimierung überträgt. Die Sendeleistung lässt sich jederzeit ändern, alles andere am Transceiver auf der Webseite nicht. EasyRIG bringt das Modem sofort zum Schweigen, wenn das SWR zu hoch ist, jemand am Gerät dreht, der Sender länger als 12 Sekunden ansteht oder 60 Sekunden lang niemand die Seite offen hat. Meldet die Seite, dass das Modem nicht antwortet, das Modem bitte von Hand ausschalten.

#### Packet Radio

Das Modem ist das Programm Direwolf, die Installation richtet es ein. Es verwendet die Soundkarte des Transceivers, ein TNC ist nicht nötig. *Bisher nur zwischen zwei Direwolf ohne Funkgerät getestet, also bitte mit Dummyload und kleiner Leistung beginnen.*

1. Unter **Audio und Spektrum** muss die Soundkarte des Transceivers gewählt sein, und CAT muss funktionieren.
2. In den Einstellungen unter **Modems** Packet Radio einschalten. 1200 Bd ist für FM auf VHF und UHF, 300 Bd für SSB auf Kurzwelle. Fast alle Stationen von Winlink arbeiten auf 2 m und 70 cm, die FTDX10 und FTDX101 nicht haben.
3. Unter **Senden und Schutz** das Senden erlauben. Der Schutz dort gilt auch für Packet Radio.
4. Auf der Seite **WINLINK** Packet Radio und die Gegenstation wählen, bei Bedarf Digipeater eintragen. Hört die Station auf einer anderen Frequenz, die Ablage eintragen, zum Beispiel `-7600` kHz auf 70 cm. Der Transceiver braucht dafür Split.
5. Das Protokoll zeigt, wie laut eine Station ankommt, ideal ist etwa 50. Einstellen lässt sich das am Transceiver mit dem Ausgangspegel für die Soundkarte. Den Sendepegel so wählen, dass das Signal nicht verzerrt klingt.

Solange eine Verbindung läuft, ist Direwolf auch aus deinem Netzwerk erreichbar, über einen Port, der jedes Mal wechselt. Ob gesendet wird, entscheidet weiterhin EasyRIG. Solche Ports bitte nicht ins Internet öffnen.

### 10. SYSTEM: Auslastung, Updates, Neustart, Terminal

Admins finden das alles in den Einstellungen unter **SYSTEM**. Die Updates des Betriebssystems gehen auch ohne Browser: `sudo bash /opt/easyrig/install.sh --system-refresh` sucht danach, `--system-upgrade` installiert sie. Nach dem Herunterfahren lässt sich der Computer nur vor Ort wieder einschalten. Vorher fragt EasyRIG, ob es die Antenne einfahren (Ultrabeam, SteppIR), den Rotor in die Parkposition drehen und den Transceiver ausschalten soll. Der Computer wartet, bis alles erledigt ist, und bleibt an, wenn etwas nicht klappt.

**Einstellungen auf diesem Gerät speichern** hält die aktuellen Einstellungen unter einem Namen fest, zum Beispiel „Zu Hause“ und „Bei einem Freund“, und lädt sie später wieder. Dabei startet EasyRIG neu. Benutzer, Logbücher und Winlink-Nachrichten bleiben unverändert.

**Einstellungen exportieren** speichert die Einstellungen von Station, Klub und allen Benutzern in einer Datei. Passwörter und Schlüssel fehlen darin, außer du schaltest sie ein und bestätigst mit deinem eigenen Passwort; dann stehen die Zugangsdaten aller Benutzer lesbar in der Datei, also gut aufbewahren. Logbücher, Winlink-Nachrichten und das Zertifikat sind nicht enthalten.

**Einstellungen importieren** übernimmt so eine Datei, zum Beispiel nach der Installation auf einem anderen Raspberry Pi: dort wie gewohnt das erste Passwort setzen, die Datei auswählen, die Anzeige prüfen und mit deinem Passwort bestätigen. EasyRIG startet dann neu. Gut zu wissen:

- Rufzeichen und Passwort des Stationsbesitzers (auf älteren Installationen „admin“) und die Einstellungen für den Remotebetrieb bleiben, wie sie auf diesem Computer sind.
- Das Senden ist ausgeschaltet. Prüfe zuerst Anschluss, Soundkarte und Schutz, dann erlaube es unter **Senden und Schutz** wieder.
- Was nicht zu diesem Computer passt (zum Beispiel eine unbekannte Soundkarte), bleibt, wie es ist, und wird vor dem Bestätigen aufgezählt.
- Benutzer werden ergänzt oder geändert, nie gelöscht. Stehen in der Datei keine Passwörter, brauchen neue Benutzer eines von dir, bevor sie sich anmelden können.
- Die Einstellungen von vorher liegen als `before-import.json` im Datenordner von EasyRIG, mit Passwörtern und nur für EasyRIG lesbar. Diese Datei kannst du importieren, um zurückzugehen.
- Eine Datei aus einer neueren Version wird abgelehnt, also EasyRIG zuerst aktualisieren.

Das Terminal fragt nach Benutzername und Passwort des Linux-Systems, nicht nach denen von EasyRIG. Für Root-Rechte `sudo` vor den Befehl setzen. Soll die Station aus dem Internet erreichbar sein, dann nur über ein VPN und mit guten Passwörtern für beides.

### Danach

| | |
|---|---|
| Aktualisieren | im Browser unter SYSTEM (EasyRIG und Betriebssystem) oder mit `sudo bash /opt/easyrig/install.sh`; Einstellungen und Logbuch bleiben |
| Ungetestete Versionen | `sudo bash /opt/easyrig/install.sh --testing` installiert die neueste, und dasselbe ohne die Option geht zurück zur freigegebenen Version |
| Aus einer privaten Kopie auf GitHub aktualisieren | beim öffentlichen Repo nicht nötig; für ein privates einmal ein GitHub-Token hinterlegen, das nur dessen Inhalt lesen darf: `sudo bash /opt/easyrig/install.sh --token` |
| Dateien aus einem Ordner unverändert installieren | in diesem Ordner: `sudo bash install.sh --local` |
| Administrator-Passwort vergessen | `sudo bash /opt/easyrig/install.sh --reset-password` |
| Entfernen | `sudo bash /opt/easyrig/install.sh --uninstall`, mit `--purge` auch das Logbuch |
| Meldungen, wenn etwas nicht klappt | `journalctl -u easyrig` |
| Ports | `/etc/easyrig.conf`; ist 443 belegt, nimmt EasyRIG 8443 |

Geht etwas nicht, speichert **SYSTEM → Protokoll → Protokoll herunterladen**, was EasyRIG in letzter Zeit gemeldet hat, und **Protokoll per E-Mail senden** schickt es an eine Adresse deiner Wahl (dafür muss unter SYSTEM der E-Mail-Versand eingerichtet sein). Es stehen Rufzeichen und Netzwerkadressen darin, aber keine Passwörter. Antwortet EasyRIG nicht mehr, startet es sich nach höchstens zwei Minuten selbst neu und vermerkt, woran es hing.

### Adresse und Name im Netzwerk

Unter **EINSTELLUNGEN > SYSTEM > Netzwerk und Remotebetrieb** siehst du die aktuelle IP-Adresse und wählst zwischen DHCP und einer festen Adresse. Damit sich niemand aussperrt, wird eine neue Adresse erst fünf Minuten lang erprobt: Melde dich unter der neuen Adresse als Administrator an, dann bleibt sie. Sonst gilt von selbst wieder die alte Einstellung, auch nach einem Stromausfall. Eine feste Adresse sollte außerhalb des Bereichs liegen, den der Router per DHCP vergibt. Das geht mit NetworkManager (Raspberry Pi OS seit 2023, die meisten Desktops), systemd-networkd und netplan (Ubuntu Server), */etc/network/interfaces* (Debian) und dhcpcd (älteres Raspberry Pi OS), aber nicht in einem Container, denn der bekommt seine Adresse von außen. Auch der Name (Hostname) lässt sich dort ändern; danach muss das Zertifikat auf deinen Geräten neu installiert werden.

### Remotebetrieb

Der Zugriff von außerhalb des lokalen Netzwerks ist zunächst ausgeschaltet. Ein Admin schaltet ihn in den Einstellungen unter **SYSTEM > Netzwerk und Remotebetrieb** ein und wählt unter **Benutzer** für jeden *lokal*, *remote* oder *beides*. Dort lässt sich auch die **Adresse von außen** eintragen, etwa von DynDNS oder aus dem VPN. **ABOUT** zeigt, ob der Remotebetrieb eingeschaltet ist und unter welchen Adressen EasyRIG erreichbar ist.

**Verwende ein VPN** wie WireGuard oder Tailscale. **Port-Forwarding ist potentiell unsicher:** Damit steht die Station offen im Internet.

**Wenn es Port-Forwarding sein muss**, zum Beispiel an einer Klubstation, dann so:

1. Legt ein Admin einen Benutzer an, bietet EasyRIG gleich den QR-Code an, falls der Benutzer mit seinem Handy dabei ist. Sonst richtet jeder den **zweiten Schritt** im lokalen Netzwerk oder über VPN selbst ein: EINSTELLUNGEN > **Passwort**, den QR-Code mit einer App wie Google Authenticator, Microsoft Authenticator, 2FAS oder Aegis scannen, den Code eingeben und die Ersatzcodes sicher aufbewahren.
2. Ein Admin schaltet unter **SYSTEM > Netzwerk und Remotebetrieb** ein: **Aus dem Internet nur mit Bestätigungscode anmelden**. Darunter steht, wer noch keinen zweiten Schritt hat. Der bekommt unter **Benutzer > Bearbeiten** einen **Einrichtungscode**, der einmal gilt, oder den **QR-Code per E-Mail**, wenn ein Mailserver eingerichtet ist. Beides nicht gemeinsam mit dem Passwort verschicken: Wer das Postfach lesen kann, hat auch den Schlüssel.
3. Nur **einen Port** auf den HTTPS-Port von EasyRIG weiterleiten (von selbst 443), nie SSH (22). Eine hohe Nummer außen, etwa 48443, hält viele automatische Versuche ab, ist aber allein kein Schutz, und für Zertifikate von Let's Encrypt braucht es dann zusätzlich Port 80.
4. Mit einem Handy im Mobilfunknetz probieren, nicht im WLAN der Station: Es muss nach einem Code gefragt werden. Wenn nicht, verbirgt der Router, woher jemand kommt. Dann die Weiterleitung wieder abschalten.
5. Lange Passwörter, für jeden einen eigenen Benutzer, und die Updates einspielen.

Wer noch keinen zweiten Schritt hat, wird bei jeder Anmeldung aufgefordert, ihn einzurichten, egal woher er kommt; **Später** schiebt es auf.

Bei mehreren Stationen jeder einen eigenen **Namen dieser Station in der App** geben, an derselben Stelle wie die Regel. Sonst zeigt die App das Rufzeichen und den Namen des Computers.

Aus dem Internet wird der Code bei jeder Anmeldung verlangt. Mit **In diesem Browser nicht mehr fragen** ist das nach 7 Tagen, sonst sobald der Browser geschlossen war.

Im lokalen Netzwerk wird nie ein Code verlangt, daher kann sich niemand endgültig aussperren. Ist ein Handy verloren, setzt ein Admin den zweiten Schritt unter **Benutzer > Bearbeiten** zurück; der Besitzer macht es bei sich selbst im lokalen Netzwerk. Die Codes hängen von der Uhrzeit ab: Die Uhren am Handy und am Computer müssen stimmen. In einer exportierten Datei mit Einstellungen ist der zweite Schritt nicht enthalten.

**Bei WireGuard braucht jedes Gerät einen eigenen Zugang** mit eigenem Schlüssel und eigener Adresse, auch Computer und Handy derselben Person. Verwenden zwei Geräte dieselbe Konfiguration, nehmen sie sich gegenseitig die Verbindung weg, und EasyRIG bleibt bei beiden hängen. Haben zwei Benutzer gleichzeitig dieselbe VPN-Adresse, meldet EasyRIG das dem Admin.

Auch ein VPN gilt als remote. Gibt der Router VPN-Geräten Adressen aus dem Heimnetz, sehen sie für EasyRIG lokal aus.

Farbschema, Sprache, Ansichten, Filter und Equalizer speichert EasyRIG für jeden Benutzer, sie sind daher an jedem Computer gleich. Mic-Gain, Kompressor und Lautstärke gelten zusätzlich je Gerät, weil sie von Mikrofon und Lautsprecher abhängen; ein neues Gerät beginnt mit den zuletzt verwendeten Werten.

### Textbefehle

Das Feld Rufzeichen nimmt auch Befehle an. Sie zählen nach **Enter** und werden nicht als QSO gespeichert:

| Eingabe | Was passiert |
|---|---|
| 160, 80, 40 … 144, 432 | auf dieses Band wechseln |
| 14234.4, 1843, 144300 | auf diese Frequenz in kHz |
| CW, SSB, USB, LSB, AM, FM | Betriebsart wechseln; SSB nimmt das übliche Seitenband |
| MIC, NOMIC | Mikrofon in Computer Audio ein oder aus |
| SYNCALL | fehlende QSOs an alle Dienste unter Third Party Integration senden (nach einer Rückfrage) und Bestätigungen holen |
| GETLOTW | neue Bestätigungen von LoTW holen |
| TEXT | diese Liste zeigen |
| ABOUT, SET | ABOUT oder die Einstellungen öffnen |
| EASYRIG | Testmodus einschalten |

### Testmodus

In das Feld Rufzeichen **easyrig** eingeben und **Enter** drücken. Ab dann lässt sich alles mit dem echten Transceiver ausprobieren oder vorführen: Es wird nichts gesendet, gespeichert, hochgeladen oder gespottet, das Senden wird nur nachgeahmt. Empfang, Frequenzwahl, Rotor und Antenne sind echt. Ein gestreifter Balken zeigt das auf allen Seiten; **Testmodus beenden** darin beendet ihn, und die Test-QSOs verschwinden. Der Testmodus gilt nur für den Benutzer, der ihn eingeschaltet hat. Winlink-Verbindungen sind währenddessen nicht möglich.

### Ohne Funkgerät ausprobieren

Am Mac oder unter Linux mit Python ab 3.9:

```sh
git clone https://github.com/AlpineRadioWaves/EasyRIG.git
cd EasyRIG
./simulation.sh
```

Dann <https://localhost:8443> öffnen. Der Code steht im Terminal. Neue Versionen kommen mit einem Klick in den Einstellungen unter **SYSTEM**, wenn der Ordner mit `git clone` geholt wurde.
