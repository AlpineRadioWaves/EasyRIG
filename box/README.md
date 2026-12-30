# EasyRIG Key (untested / ungetestet)

A small USB box for paddle, straight key, PTT button and VFO knob, made from a Raspberry Pi Pico or Pico W. It gets its power from the USB port and needs no driver.

> ⚠️ **UNTESTED.** Firmware and wiring have not been tried with real parts yet, the firmware has only run in a simulated Pico. Build it at your own risk.

EasyRIG itself does not use the box yet; until then `test.html` shows whether everything works. [Deutsch weiter unten](#deutsch)

![Wiring](wiring-en.svg)

## Parts

- Raspberry Pi Pico or Pico W and a USB **data** cable
- stereo socket 6.35 mm for the paddle, a second socket for the straight key
- a push button for PTT and one for switching
- rotary encoder 5–24 V, NPN open collector, 600 pulses, with a knob for its 6 mm shaft
- 2 resistors of 4.7 kΩ
- optional: passive piezo buzzer; LED with a resistor of 330 Ω

## Wiring

| Part | Pico | Pin |
|---|---|---|
| Paddle, tip (dit) | GP2 | 4 |
| Paddle, ring (dah) | GP3 | 5 |
| Straight key, tip | GP4 | 6 |
| PTT button | GP5 | 7 |
| Encoder A, and 4.7 kΩ to 3V3 | GP6 | 9 |
| Encoder B, and 4.7 kΩ to 3V3 | GP7 | 10 |
| Button | GP8 | 11 |
| Buzzer + | GP9 | 12 |
| LED +, through 330 Ω | GP10 | 14 |
| Encoder plus | VBUS (5 V) | 40 |
| Resistors | 3V3 OUT | 36 |
| Sleeves, second contacts, encoder minus and shield | GND | 3, 8, 13, 18, 23, 28, 38 |

- **Measure the encoder first.** Connect only 5 V and GND and measure the voltage between A and GND, then between B and GND, while turning slowly. If the meter shows 5 V, the encoder must not go to the Pico this way: its inputs take 3.3 V at the most.
- The wire colours differ between makers. The label or data sheet of the encoder counts.
- A mono plug in the paddle socket connects ring and sleeve, which is a pressed dah lever. The box goes silent after 10 seconds. Use the other socket for a straight key.
- Contacts only, no voltage: do not connect the box in parallel to the key socket of a radio.

## Loading the firmware

1. Hold the BOOTSEL button on the Pico and plug in the USB cable. A drive called RPI-RP2 appears.
2. Copy `EasyRIG-Key.uf2` to that drive. It disappears and the box is ready.

For a later firmware you need not open the box: hold the switching button while you plug in the cable, and the drive appears again.

## Testing

Download `test.html`, open it with Chrome or Edge, click “Connect” and allow access to MIDI devices. The page shows key, PTT, button and knob and plays the tone. If the knob turns the wrong way round, swap A and B.

## Messages (for developers)

The box is a USB MIDI device called “EasyRIG Key”, channel 1. The keyer runs in the box, so the length of the elements does not depend on the computer.

| Direction | Message | Meaning |
|---|---|---|
| to the PC | Pitch bend | time of the note that follows, 14 bits in quarters of a millisecond |
| to the PC | Note 60 / 62 / 64 | key / PTT / button, on and off |
| to the PC | CC 16 | knob: 64 + steps, at most every 5 ms |
| to the PC | CC 116 | every 100 ms while pressed: bit 0 key, bit 1 PTT. If it stays away, stop transmitting. |
| to the PC | CC 117, CC 118 | version of firmware and protocol, answer to CC 119 |
| to the box | CC 20 | speed, 5–60 WpM |
| to the box | CC 21 | 0 iambic A, 1 iambic B, 2 straight key at the paddle socket |
| to the box | CC 22 | 64 and above: paddle swapped |
| to the box | CC 23, CC 24 | buzzer volume 0–127, pitch in 10 Hz (30–120) |
| to the box | CC 25 | encoder: quarter steps per step (12 for 600 pulses, 4 for an EC11) |
| to the box | CC 26 | LED, 64 and above is on |
| to the box | CC 119 | hello |

Building with the Pico SDK 2.x: `cmake -S . -B build && cmake --build build`. Testing the logic on the PC: `gcc -Wall -o /tmp/t test_logic.c && /tmp/t`. The USB numbers 0xCAFE/0x4552 are test numbers, for building your own only, not for selling.

Licence: GPLv3 like EasyRIG; for the parts of the Pico SDK and TinyUSB see `LICENSES.txt`.

---

## Deutsch

Eine kleine USB-Box für Paddle, Straight Key, PTT-Taste und VFO-Knopf, gebaut aus einem Raspberry Pi Pico oder Pico W. Strom bekommt sie über USB, einen Treiber braucht sie nicht.

> ⚠️ **UNGETESTET.** Firmware und Anschlussplan wurden noch nicht mit echten Teilen ausprobiert, die Firmware lief bisher nur in einem nachgebildeten Pico. Nachbau auf eigenes Risiko.

EasyRIG selbst nutzt die Box noch nicht; bis dahin zeigt `test.html`, ob alles funktioniert.

![Anschlussplan](wiring-de.svg)

### Teile

- Raspberry Pi Pico oder Pico W und ein USB-**Datenkabel**
- Stereo-Buchse 6,35 mm für das Paddle, eine zweite Buchse für den Straight Key
- je ein Taster für PTT und zum Umschalten
- Drehgeber 5–24 V, NPN mit offenem Kollektor, 600 Impulse, mit Knopf für die 6-mm-Achse
- 2 Widerstände 4,7 kΩ
- nach Wunsch: passiver Piezo-Summer; LED mit Widerstand 330 Ω

### Anschlüsse

| Teil | Pico | Pin |
|---|---|---|
| Paddle, Spitze (Punkt) | GP2 | 4 |
| Paddle, Ring (Strich) | GP3 | 5 |
| Straight Key, Spitze | GP4 | 6 |
| PTT-Taste | GP5 | 7 |
| Drehgeber A, dazu 4,7 kΩ an 3V3 | GP6 | 9 |
| Drehgeber B, dazu 4,7 kΩ an 3V3 | GP7 | 10 |
| Umschalttaste | GP8 | 11 |
| Summer + | GP9 | 12 |
| LED +, über 330 Ω | GP10 | 14 |
| Drehgeber Plus | VBUS (5 V) | 40 |
| Widerstände | 3V3 OUT | 36 |
| Schäfte, zweite Kontakte, Drehgeber Minus und Schirm | GND | 3, 8, 13, 18, 23, 28, 38 |

- **Den Drehgeber zuerst messen.** Nur 5 V und GND anschließen und die Spannung zwischen A und GND, dann zwischen B und GND messen, dabei langsam drehen. Zeigt das Messgerät 5 V, darf der Drehgeber so nicht an den Pico: Dessen Eingänge vertragen höchstens 3,3 V.
- Die Farben der Drähte sind je nach Hersteller verschieden. Es gilt das Etikett oder Datenblatt des Drehgebers.
- Ein Mono-Stecker in der Paddle-Buchse verbindet Ring und Schaft, das ist wie ein gedrückter Strich-Hebel. Nach 10 Sekunden schweigt die Box. Für den Straight Key die andere Buchse nehmen.
- Nur Kontakte, keine Spannung: Die Box nicht parallel an die Tastenbuchse eines Funkgeräts hängen.

### Firmware laden

1. Die Taste BOOTSEL am Pico halten und das USB-Kabel anstecken. Ein Laufwerk namens RPI-RP2 erscheint.
2. `EasyRIG-Key.uf2` auf dieses Laufwerk kopieren. Es verschwindet, und die Box ist fertig.

Für eine spätere Firmware muss die Box nicht geöffnet werden: Die Umschalttaste beim Anstecken halten, dann erscheint das Laufwerk wieder.

### Testen

`test.html` herunterladen, mit Chrome oder Edge öffnen, auf „Verbinden“ klicken und den Zugriff auf MIDI-Geräte erlauben. Die Seite zeigt Taste, PTT, Umschalttaste und Knopf und spielt den Ton. Dreht der Knopf falsch herum, A und B tauschen.
