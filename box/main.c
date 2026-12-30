// EasyRIG Key: morse paddle, straight key, PTT and a tuning knob on a USB cable. For a Raspberry Pi Pico, with or without W.
//
// The computer sees a MIDI device. That needs no driver, and a web page gets it even when another window is in front.
// What the messages mean is in README.md. Part of EasyRIG, GPL-3.0-or-later.

#include <stdlib.h>

#include "hardware/clocks.h"
#include "hardware/pwm.h"
#include "hardware/sync.h"
#include "pico/bootrom.h"
#include "pico/stdlib.h"
#include "tusb.h"

#include "logic.h"

#define VERSION 1
#define PROTOCOL 1

// Every contact connects its pin to GND.
enum { PIN_LEFT = 2, PIN_RIGHT = 3, PIN_KEY = 4, PIN_PTT = 5, PIN_A = 6, PIN_B = 7, PIN_BUTTON = 8, PIN_SOUND = 9, PIN_LED = 10 };

enum { NOTE_KEY = 60, NOTE_PTT = 62, NOTE_BUTTON = 64 };
enum {
    CC_KNOB = 16, CC_SPEED = 20, CC_MODE = 21, CC_SWAP = 22, CC_VOLUME = 23, CC_PITCH = 24, CC_DIVIDE = 25, CC_LED = 26,
    CC_ALIVE = 116, CC_VERSION = 117, CC_PROTOCOL = 118, CC_HELLO = 119
};

static volatile knob_t wheel;
static keyer_t morse;
static unsigned volume = 64, pitch = 600, divide = 12;
static bool light;

// -- sound ------------------------------------------------------------------

static void sound(bool on) {
    uint slice = pwm_gpio_to_slice_num(PIN_SOUND);
    uint32_t top = 1000000 / pitch;  // the counter runs with 1 MHz
    pwm_set_wrap(slice, top - 1);
    pwm_set_gpio_level(PIN_SOUND, on ? top * volume / 254 : 0);  // 127: half of the time, that is the loudest
}

static void sound_begin(void) {
    gpio_set_function(PIN_SOUND, GPIO_FUNC_PWM);
    uint slice = pwm_gpio_to_slice_num(PIN_SOUND);
    pwm_set_clkdiv(slice, (float)clock_get_hz(clk_sys) / 1000000);
    sound(false);
    pwm_set_enabled(slice, true);
}

// -- MIDI -------------------------------------------------------------------

static void say(uint8_t kind, uint8_t a, uint8_t b) {
    uint8_t message[3] = {kind, a, b};
    if (tud_midi_mounted()) tud_midi_stream_write(0, message, 3);
}

// When it happened, in steps of a quarter of a millisecond, and then what. So it does not matter if the computer is late.
static void tell(uint8_t note, bool on, uint64_t at) {
    uint32_t time = at / 250;
    say(0xE0, time & 127, time >> 7 & 127);
    say(on ? 0x90 : 0x80, note, on ? 127 : 0);
}

static void obey(uint8_t what, uint8_t value) {
    switch (what) {
        case CC_SPEED: keyer_speed(&morse, value); break;
        case CC_MODE:
            if (value < MODES) morse.mode = value;
            break;
        case CC_SWAP: morse.swap = value >= 64; break;
        case CC_VOLUME: volume = value; break;
        case CC_PITCH:
            if (value >= 30 && value <= 120) pitch = value * 10;
            break;
        case CC_DIVIDE:
            if (value) divide = value;
            break;
        case CC_LED: light = value >= 64; break;
        case CC_HELLO:
            say(0xB0, CC_VERSION, VERSION);
            say(0xB0, CC_PROTOCOL, PROTOCOL);
            break;
    }
}

static void listen(void) {
    uint8_t packet[4];
    while (tud_midi_available() && tud_midi_packet_read(packet))
        if ((packet[0] & 15) == 0xB && packet[1] == 0xB0) obey(packet[2], packet[3]);
}

// -- the box ----------------------------------------------------------------

static bool look(repeating_timer_t *timer) {
    (void)timer;
    knob((knob_t *)&wheel, gpio_get_all() >> PIN_A & 3);
    return true;
}

int main(void) {
    for (uint pin = PIN_LEFT; pin <= PIN_BUTTON; pin++) {
        gpio_init(pin);
        gpio_pull_up(pin);
    }
    gpio_init(PIN_LED);
    gpio_set_dir(PIN_LED, GPIO_OUT);
    sleep_ms(20);

    // The button held while the cable is plugged in: ready for a new firmware, without opening the box.
    int held = 0;
    while (held < 50 && !gpio_get(PIN_BUTTON)) { sleep_ms(10); held++; }
    if (held == 50) reset_usb_boot(0, 0);

    sound_begin();
    morse.mode = IAMBIC_B;
    keyer_speed(&morse, 20);
    keyer_reset(&morse, time_us_64());
    wheel.pins = gpio_get_all() >> PIN_A & 3;
    static repeating_timer_t timer;
    add_repeating_timer_us(-40, look, NULL, &timer);  // 25,000 times a second: ten turns a second with 600 pulses
    tusb_init();

    contact_t left = {0}, right = {0}, key = {0}, ptt = {0}, button = {0};
    bool ptt_was = false, button_was = false, there = false;
    int32_t rest = 0;
    uint64_t turn = 0, alive = 0, hello = 0;
    while (true) {
        tud_task();
        listen();
        uint64_t now = time_us_64();
        uint32_t closed = ~gpio_get_all();
#define CLOSED(pin) (closed >> (pin) & 1)

        if (keyer(&morse, contact(&left, CLOSED(PIN_LEFT), now, STUCK_US), contact(&right, CLOSED(PIN_RIGHT), now, STUCK_US), contact(&key, CLOSED(PIN_KEY), now, STUCK_US), now)) {
            sound(morse.down);
            tell(NOTE_KEY, morse.down, morse.at);
            hello = 0;
        }
        bool pressed = contact(&ptt, CLOSED(PIN_PTT), now, 0);
        if (pressed != ptt_was) tell(NOTE_PTT, ptt_was = pressed, now);
        pressed = contact(&button, CLOSED(PIN_BUTTON), now, 0);
        if (pressed != button_was) tell(NOTE_BUTTON, button_was = pressed, now);

        if (now >= turn) {
            turn = now + 5000;
            uint32_t state = save_and_disable_interrupts();
            int32_t quarters = wheel.quarters;
            wheel.quarters = 0;
            restore_interrupts(state);
            int32_t steps = knob_steps(&rest, quarters, divide, 63);
            if (steps) say(0xB0, CC_KNOB, 64 + steps);
        }
        // While something is pressed the page hears that ten times a second. If that ends, it stops transmitting.
        if ((morse.down || ptt_was) && now >= alive) {
            alive = now + 100000;
            say(0xB0, CC_ALIVE, morse.down | ptt_was << 1);
        }
        // A short beep when the computer has recognised the box.
        if (tud_mounted() != there) {
            there = !there;
            if (there && !morse.down) { sound(true); hello = now + 60000; }
        }
        if (hello && now >= hello) { sound(false); hello = 0; }
        gpio_put(PIN_LED, there && (light || morse.down || ptt_was || (now >> 20 & 1)));
    }
}
