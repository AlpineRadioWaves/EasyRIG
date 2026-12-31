"""Auto-Level: finds the level for sending FT8, FT4, FT2 and PSK at which the ALC of the radio stays quiet.

It begins low and gets louder until the radio shows nearly the power it is set to. If the ALC moves too much before, the
level goes back to the last one that was good, and then only halfway towards the one that was too loud, until both are close
together. There it stays: many radios go from no ALC to a lot of it within a decibel, so looking for this point again in every
transmission would overdrive them every time. What was found is kept for each band, because it differs.
"""

import array
import math
import time

LIMIT = 0.05  # more than this the ALC must not show
QUIET = 0.03  # up to here it does not mean anything: an FTDX101D shows 2 % all the time, even without any sound
FIRST = 0.03  # the level on a band that is not known yet, -30 dB
LOWEST, HIGHEST = 0.01, 1.0  # -40 dB, as far as the slider goes
BLIND = 0.5  # as far as it goes if the radio shows no power
ENOUGH, WEAK = 0.85, 0.8  # of the power that is set: here it is loud enough; below this the sound card may be too quiet
WAIT = 1.0  # seconds until a change has gone through the sound card and the radio
STEP, BIG, HUGE = 1.12, 1.4, 2.0  # 1 dB, 3 dB while the goal is far away, and 6 dB while there is hardly any power
CLOSE = 1.07  # so close together, 0.6 dB, the good level and the one that is too loud are left alone
IDLE = 0.12  # as much as an ALC meter may show without any reason


def scaled(samples, before, after):
    """The sound with its level. From one level to another it slides, because a jump would be heard as a click and drive the ALC."""
    if before == after:
        return array.array("h", [int(v * after) for v in samples]).tobytes()
    step = (after - before) / max(1, len(samples))
    return array.array("h", [int(v * (before + i * step)) for i, v in enumerate(samples)]).tobytes()


class AutoLevel:
    def __init__(self, config, rig, changed):
        self.config, self.rig, self.changed = config, rig, changed  # changed(levels) tells the page
        self.key, self.gain = "", 0.0
        self._until, self._mark, self._steps, self._measured = 0.0, None, [], False
        self._good, self._bad = {}, {}  # for each key: the loudest level without too much ALC, the quietest one with it
        self._rest, self._low = {}, None  # what the ALC meter shows without any reason; where getting quieter began
        self._steady, self._share, self._known, self._start = True, 1.0, {}, FIRST
        self.testing = lambda: False  # nothing is really sent: nothing can be learned from the radio, and what was found stays
        self.output, self._moved = None, 0  # output(1 or -1) makes the sound card louder or quieter

    def possible(self):
        return "ALC" in (self.rig.caps or {}).get("meters", [])

    def active(self):
        return not self.testing() and bool(self.config["ft"].get("level_auto", True)) and self.possible()

    def levels(self):
        return self.config["ft"].get("found") or {}

    def adopt(self, gain):
        """Switched on again: whoever has set a lower level by hand had a reason, so begin there."""
        band = "%s " % self.rig.state["band"]
        lower = {k: gain if k.startswith(band) and LOWEST <= gain < v else v for k, v in self.levels().items()}
        self._good, self._bad = {}, {}
        if lower != self.levels():
            self._save(lower)
            self.changed(lower)

    def begin(self, kind, steady=True, share=1.0):
        """kind: ft or psk. A transmission starts. Not steady: several signals at once have less power on average, which is no reason to get louder. share: how much of the power that is set such a signal has on average."""
        self._steady, self._share = steady, share
        self.key = "%s %s" % (self.rig.state["band"], kind)
        others = [v for k, v in self.levels().items() if k.endswith(" " + kind)]
        self.gain = self.levels().get(self.key) or max(LOWEST, min([FIRST, *(v * 0.7 for v in others)]))
        if self._known.get(self.key) != self._conditions():
            self._known[self.key] = self._conditions()
            self._good.pop(self.key, None)
            self._bad.pop(self.key, None)
        self._steps, self._measured, self._low, self._start = [], False, None, self.gain
        self._wait(time.monotonic())

    def _wait(self, now):
        self._until, self._mark = now + WAIT, None

    def _set(self, gain, now):
        self.gain = round(max(LOWEST, min(HIGHEST, gain)), 4)
        self._wait(now)
        self.changed({**self.levels(), self.key: self.gain})

    def _goal(self):
        """The power that is set, in the unit of the meter. None if that is not known."""
        state = self.rig.state
        part, watts = (state.get("levels") or {}).get("RFPOWER"), state.get("watts")
        if not part:
            return None
        if "RFPOWER_METER_WATTS" in state["meters"]:
            return part * watts * self._share if watts else None
        return part * self._share

    def value(self):
        """The level for the next piece of sound."""
        now = time.monotonic()
        if now < self._until:
            return self.gain
        if self._mark is None:
            self._mark = self.rig.readings
        if self.rig.readings < self._mark + 2:  # the first of them may have begun before
            return self.gain
        meters = self.rig.state["meters"]
        alc, power = meters.get("ALC"), meters.get("RFPOWER_METER_WATTS", meters.get("RFPOWER_METER"))
        self._mark = None
        if alc is None:
            return self.gain
        self._measured = True
        alc = max(0.0, alc - self._rest.get(self.key, 0))
        if alc > LIMIT:
            self._down(alc, now)
        elif not self._steady:
            pass
        elif alc <= QUIET:
            self._up(power, now)
        else:
            self._good[self.key], self._low, self._steps = self.gain, None, []  # it moves a little: as loud as it may be
        return self.gain

    def _conditions(self):
        """What was found counts only as long as this stays the same."""
        return self._goal(), (self.rig.state.get("rear") or {}).get("gain")

    def _down(self, alc, now):
        """The ALC moves too much."""
        if self._low and self._low[1] - alc < 0.01 and self.gain < self._low[0] * 0.6:
            # Clearly less sound and still the same: the meter of this radio does not begin at zero.
            self._rest[self.key] = max(self._rest.get(self.key, 0), min(alc, IDLE)) if alc <= IDLE else 0
            if alc <= IDLE:
                self._bad.pop(self.key, None)
                self._low = None
                self._set(self._start, now)
                return
        self._low = self._low or (self.gain, alc)
        bad = self._bad[self.key] = min(self.gain, self._bad.get(self.key, HIGHEST * 2))
        good = self._good.get(self.key)
        self._steps = []
        if good and good < bad * 0.995:
            self._set(good, now)
            return
        self._good.pop(self.key, None)
        if self.gain <= LOWEST * 1.02:
            self._mixer(-1, now)
        else:
            self._set(self.gain * (0.5 if alc > 0.3 else 0.7 if alc > 0.1 else 0.84), now)

    def _up(self, power, now):
        """The ALC does not move."""
        goal, bad = self._goal(), self._bad.get(self.key)
        self._good[self.key], self._low = self.gain, None
        if power and goal and power >= goal * ENOUGH:
            self._steps = []
            return
        if bad and bad < self.gain * CLOSE:  # just below the point where the ALC begins
            return
        # Four steps louder and not more power: this radio is at its end without showing any ALC.
        self._steps = [*self._steps[-4:], (self.gain, power)]
        if len(self._steps) == 5 and power and power <= (self._steps[0][1] or 0) * 1.05:
            self._bad[self.key], self._good[self.key] = self._steps[0][0] * 1.01, self._steps[0][0]
            self._steps = []
            self._set(self._good[self.key], now)
            return
        top = HIGHEST if power else BLIND
        if self.gain * 1.01 >= top:
            if power is not None and goal and self.gain >= HIGHEST * 0.99 and (power or 0) < goal * WEAK:
                self._mixer(1, now)
            return
        step = STEP
        if power is not None and goal:  # the power grows with the square of the level
            near = math.sqrt(goal * ENOUGH * 1.05 / max(power, goal * 0.001))
            step = max(1.02, min(near, HUGE if near > 5 else BIG if near > 1.6 else STEP))
        wanted = min(self.gain * step, top)
        self._set(math.sqrt(self.gain * bad) if bad and wanted > bad * 0.99 else wanted, now)

    def _mixer(self, way, now):
        """The level alone cannot do it: the output of the sound card has to become louder or quieter."""
        if self.output and self._moved < 6:
            self._moved += 1
            self._good.pop(self.key, None)
            self._bad.pop(self.key, None)
            self._steps, self._low = [], None
            if way > 0:  # what is louder in the sound card has to be quieter here at first
                self._set(self.gain * 0.5, now)
            self.output(way)
            self._until = now + WAIT * 1.5

    def end(self):
        if self._measured and self.levels().get(self.key) != self.gain:
            self._save({**self.levels(), self.key: self.gain})

    def _save(self, levels):
        self.config["ft"] = {**self.config["ft"], "found": levels}
        self.config.save()
