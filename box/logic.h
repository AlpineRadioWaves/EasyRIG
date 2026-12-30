// EasyRIG Key: contacts, keyer and tuning knob without anything that belongs to the hardware, so that test_logic.c can try it on any computer.
// All times are microseconds of a clock that never goes back.
#ifndef LOGIC_H
#define LOGIC_H

#include <stdbool.h>
#include <stdint.h>

#define QUIET_US 5000        // a contact bounces for less than this
#define STUCK_US 10000000    // a key held longer than this is a plug in the wrong socket, not a hand

// -- contacts ---------------------------------------------------------------

// The first touch counts at once, and then nothing for a moment. That way bouncing costs no time.
typedef struct {
    bool on, armed;
    uint64_t quiet, since;
} contact_t;

// limit: longest time closed in microseconds, 0 for no limit. What is closed from the start or for too long counts again after it was open.
static inline bool contact(contact_t *c, bool closed, uint64_t now, uint64_t limit) {
    if (!c->armed) {
        c->on = false;
        if (closed) c->quiet = now + QUIET_US;
        else if (now >= c->quiet) c->armed = true;
        return false;
    }
    if (closed != c->on && now >= c->quiet) {
        c->on = closed;
        c->quiet = now + QUIET_US;
        c->since = now;
    }
    if (c->on && limit && now - c->since > limit) {
        c->on = c->armed = false;
        c->quiet = now + QUIET_US;
    }
    return c->on;
}

// -- keyer ------------------------------------------------------------------

enum { IAMBIC_A, IAMBIC_B, STRAIGHT, MODES };

typedef struct {
    uint8_t mode;
    bool swap;
    uint32_t dit;            // length of a dit
    bool down;               // the key
    uint64_t at;             // when it changed, exactly
    bool running, held[2], memory[2];
    uint8_t last;            // 0 dit, 1 dah
    uint64_t next;           // end of the element or of the pause after it
} keyer_t;

static inline void keyer_speed(keyer_t *k, unsigned wpm) {
    k->dit = 1200000u / (wpm < 5 ? 5 : wpm > 60 ? 60 : wpm);
}

static inline void keyer_reset(keyer_t *k, uint64_t now) {
    if (k->down) { k->down = false; k->at = now; }
    k->running = k->held[0] = k->held[1] = k->memory[0] = k->memory[1] = false;
    k->last = 1;
    k->next = now;
}

// Call it often. Returns true when the key went down or up, see down and at. left, right: the paddles; key: a straight key in its own socket.
static inline bool keyer(keyer_t *k, bool left, bool right, bool key, uint64_t now) {
    bool now_held[2] = {k->swap ? right : left, k->swap ? left : right};
    if (key || k->mode == STRAIGHT) {
        bool want = key || left || right;
        k->running = k->memory[0] = k->memory[1] = false;
        k->held[0] = now_held[0];
        k->held[1] = now_held[1];
        k->next = now;
        if (want == k->down) return false;
        k->down = want;
        k->at = now;
        return true;
    }
    for (int side = 0; side < 2; side++) {
        if (now_held[side] && !k->held[side]) k->memory[side] = true;
        k->held[side] = now_held[side];
    }
    if (k->down) {
        if (k->running && now < k->next) return false;
        k->down = false;
        k->at = k->running ? k->next : now;
        k->running = true;
        k->next = k->at + k->dit;
        return true;
    }
    if (k->running && now < k->next) return false;
    int other = !k->last, side = k->memory[other] || k->held[other] ? other : k->memory[k->last] || k->held[k->last] ? k->last : -1;
    if (side < 0) {
        k->running = false;
        k->last = 1;  // both at once begin with a dit
        return false;
    }
    k->at = k->running ? k->next : now;  // the rhythm does not depend on when somebody looked
    k->running = k->down = true;
    k->memory[side] = false;
    k->last = side;
    // Iambic B: a squeeze during this element brings one more, even if both are let go meanwhile.
    if (k->mode == IAMBIC_B && k->held[!side]) k->memory[!side] = true;
    k->next = k->at + (side ? 3 : 1) * k->dit;
    return true;
}

// -- tuning knob ------------------------------------------------------------

typedef struct {
    uint8_t pins;            // A and B as they were
    int32_t quarters;        // four for each pulse
} knob_t;

static inline void knob(knob_t *k, uint8_t pins) {
    static const int8_t way[16] = {0, 1, -1, 0, -1, 0, 0, 1, 1, 0, 0, -1, 0, -1, 1, 0};  // both changed at once: too fast or a disturbance
    k->quarters += way[k->pins << 2 | pins];
    k->pins = pins;
}

// Whole steps from quarters; the rest stays. A shaft that trembles between two quarters gives none.
static inline int32_t knob_steps(int32_t *rest, int32_t quarters, int32_t divide, int32_t most) {
    *rest += quarters;
    int32_t steps = *rest / divide;
    if (steps > most) steps = most;
    if (steps < -most) steps = -most;
    *rest -= steps * divide;
    return steps;
}

#endif
