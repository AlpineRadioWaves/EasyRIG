// Tries logic.h on this computer:  cc -Wall -Wextra -o /tmp/test_logic test_logic.c && /tmp/test_logic
#include <stdio.h>
#include <string.h>

#include "logic.h"

static int bad;
#define CHECK(what) do { if (!(what)) { bad++; printf("line %d: %s\n", __LINE__, #what); } } while (0)

typedef struct { uint64_t from, to; int left, right, key; } touch_t;  // milliseconds

// Plays touches and returns what was keyed, "." and "-", with " " after a pause of more than two dits. Checks the lengths, too.
static const char *play(int mode, int wpm, bool swap, const touch_t *touches, int count, uint64_t tick, uint64_t until) {
    static char out[200];
    keyer_t k = {.mode = mode, .swap = swap};
    keyer_speed(&k, wpm);
    keyer_reset(&k, 0);
    int n = 0;
    bool hand = mode == STRAIGHT || touches[0].key;
    uint64_t begun = 0, ended = 0;
    for (uint64_t now = 0; now < until * 1000; now += tick) {
        bool l = false, r = false, s = false;
        for (int i = 0; i < count; i++) if (now >= touches[i].from * 1000 && now < touches[i].to * 1000) { l |= touches[i].left; r |= touches[i].right; s |= touches[i].key; }
        if (!keyer(&k, l, r, s, now)) continue;
        if (k.down) {
            if (n && k.at - ended > 2 * k.dit) out[n++] = ' ';
            else if (n && !hand) CHECK(k.at - ended == k.dit);
            begun = k.at;
        } else {
            uint64_t length = k.at - begun;
            ended = k.at;
            if (!hand) CHECK(length == k.dit || length == 3 * k.dit);
            out[n++] = length > 2 * k.dit ? '-' : '.';
        }
    }
    CHECK(!k.down);
    out[n] = 0;
    return out;
}
#define PLAY(mode, swap, tick, ...) play(mode, 20, swap, (touch_t[]){__VA_ARGS__}, sizeof((touch_t[]){__VA_ARGS__}) / sizeof(touch_t), tick, 3000)
#define SAME(a, b) do { const char *got = a; if (strcmp(got, b)) { bad++; printf("line %d: \"%s\" instead of \"%s\"\n", __LINE__, got, b); } } while (0)

int main(void) {
    // 20 words a minute: a dit is 60 ms.
    for (int tick = 50; tick <= 1500; tick += 1450) {  // also when the loop is slow the rhythm is exact
        SAME(PLAY(IAMBIC_B, false, tick, {10, 30, 1, 0, 0}), ".");
        SAME(PLAY(IAMBIC_B, false, tick, {10, 30, 0, 1, 0}), "-");
        SAME(PLAY(IAMBIC_B, true, tick, {10, 30, 1, 0, 0}), "-");
        SAME(PLAY(IAMBIC_B, false, tick, {10, 300, 1, 0, 0}), "...");
        SAME(PLAY(IAMBIC_B, false, tick, {10, 60, 1, 0, 0}, {80, 100, 0, 1, 0}), ".-");  // a touch in the pause is remembered
        SAME(PLAY(IAMBIC_B, false, tick, {10, 40, 1, 0, 0}, {900, 930, 0, 1, 0}), ". -");
        // C: dah first, then squeezed and let go during the last dah: only B adds the dit
        SAME(PLAY(IAMBIC_A, false, tick, {10, 440, 0, 1, 0}, {50, 440, 1, 0, 0}), "-.-");
        SAME(PLAY(IAMBIC_B, false, tick, {10, 440, 0, 1, 0}, {50, 440, 1, 0, 0}), "-.-.");
        SAME(PLAY(IAMBIC_B, false, tick, {10, 40, 0, 0, 1}, {60, 260, 0, 0, 1}), ".-");  // the straight key works with every kind
        SAME(PLAY(STRAIGHT, false, tick, {10, 40, 1, 0, 0}, {100, 300, 1, 0, 0}, {1000, 1050, 0, 1, 0}), ".- .");
    }
    SAME(PLAY(IAMBIC_B, false, 50, {10, 500, 1, 1, 0}), ".-.-.");  // both at the same time begin with a dit
    keyer_t k = {.mode = IAMBIC_B};
    keyer_speed(&k, 0); CHECK(k.dit == 240000);
    keyer_speed(&k, 127); CHECK(k.dit == 20000);
    keyer_reset(&k, 0);
    CHECK(keyer(&k, true, false, false, 0) && k.down);
    k.mode = STRAIGHT;  // changed in the middle of an element
    CHECK(keyer(&k, false, false, false, 9) && !k.down && k.at == 9);
    k.mode = STRAIGHT;
    CHECK(keyer(&k, true, false, false, 100) && k.down);
    k.mode = IAMBIC_A;
    CHECK(keyer(&k, true, false, false, 200) && !k.down);

    // Contacts: bouncing neither delays nor doubles, and what is closed at the start does not count.
    contact_t c = {0};
    int changes = 0;
    bool was = false;
    for (uint64_t now = 0; now < 60000; now += 100) {
        bool closed = now >= 20000 && now < 40000;
        if ((now >= 20000 && now < 23000) || (now >= 40000 && now < 43000)) closed = now / 100 % 2 == 0;
        bool on = contact(&c, closed, now, 0);
        if (on && !was) CHECK(now == 20000);
        changes += on != was;
        was = on;
    }
    CHECK(changes == 2 && !was);
    c = (contact_t){0};
    for (uint64_t now = 0; now < 1000000; now += 1000) CHECK(!contact(&c, true, now, 0));
    CHECK(!contact(&c, false, 1000000, 0) && !contact(&c, false, 1006000, 0) && contact(&c, true, 1007000, 0));
    uint64_t end = 0;  // a paddle that never opens
    for (uint64_t now = 1007000; now < 15000000; now += 1000) if (contact(&c, true, now, STUCK_US)) end = now;
    CHECK(end >= 11000000 && end <= 11008000);
    CHECK(!contact(&c, false, 15000000, STUCK_US) && !contact(&c, false, 15010000, STUCK_US) && contact(&c, true, 15011000, STUCK_US));

    // The knob: one turn with 600 pulses, both ways, a trembling shaft, and a jump.
    static const uint8_t order[4] = {0, 1, 3, 2};
    knob_t w = {0};
    for (int i = 1; i <= 2400; i++) knob(&w, order[i % 4]);
    CHECK(w.quarters == 2400);
    for (int i = 2399; i >= 1200; i--) knob(&w, order[i % 4]);
    CHECK(w.quarters == 1200);
    w = (knob_t){0};
    knob(&w, 3);
    CHECK(w.quarters == 0);
    int32_t rest = 0, sum = 0;
    CHECK(knob_steps(&rest, 2400, 12, 63) == 63);
    for (int i = 0; i < 10; i++) sum += knob_steps(&rest, 0, 12, 63);
    CHECK(sum == 137 && rest == 0);
    CHECK(knob_steps(&rest, 11, 12, 63) == 0 && knob_steps(&rest, 1, 12, 63) == 1);
    for (int i = 0; i < 100; i++) CHECK(knob_steps(&rest, i % 2 ? 1 : -1, 12, 63) == 0);
    CHECK(knob_steps(&rest, -24, 12, 63) == -2);
    puts(bad ? "FAILED" : "all good");
    return bad != 0;
}
