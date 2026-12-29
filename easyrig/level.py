"""Auto-Level: finds the level for sending FT8, FT4, FT2 and PSK at which the ALC of the radio stays quiet.

It begins low and gets louder until the radio shows nearly the power it is set to. If the ALC moves before, the level goes
clearly below that point and stays there: many radios go from no ALC to a lot of it within a decibel, so looking for this
point again in every transmission would overdrive them every time. What was found is kept for each band, because it differs.
"""

import array
import math
import time

LIMIT = 0.03  # more than this the ALC must not show
FIRST = 0.03  # the level on a band that is not known yet, -30 dB
LOWEST, HIGHEST = 0.01, 1.0  # -40 dB, as far as the slider goes
BLIND = 0.5  # as far as it goes if the radio shows no power
ENOUGH, WEAK = 0.85, 0.6  # of the power that is set: here it is loud enough; below this it may be tried once more
WAIT = 1.0  # seconds until a change has gone through the sound card and the radio
STEP, BIG = 1.12, 1.26  # 1 dB, and 2 dB while the goal is far away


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
        self._tops, self._tried = {}, {}  # for each key: not louder than this; under which conditions a second try has failed
        self._steady = True
        self._again = False  # the one try of this transmission has been used

    def possible(self):
        return "ALC" in (self.rig.caps or {}).get("meters", [])

    def active(self):
        return bool(self.config["ft"].get("level_auto", True)) and self.possible()

    def levels(self):
        return self.config["ft"].get("found") or {}

    def adopt(self, gain):
        """Switched on again: whoever has set a lower level by hand had a reason, so begin there."""
        band = "%s " % self.rig.state["band"]
        lower = {k: gain if k.startswith(band) and LOWEST <= gain < v else v for k, v in self.levels().items()}
        self._tops, self._tried = {}, {}
        if lower != self.levels():
            self._save(lower)
            self.changed(lower)

    def begin(self, kind, steady=True):
        """kind: ft or psk. A transmission starts. Not steady: several signals at once have less power on average, which is no reason to get louder."""
        self._steady = steady
        self.key = "%s %s" % (self.rig.state["band"], kind)
        others = [v for k, v in self.levels().items() if k.endswith(" " + kind)]
        self.gain = self.levels().get(self.key) or max(LOWEST, min([FIRST, *(v * 0.7 for v in others)]))
        self._steps, self._measured, self._again = [], False, False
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
            return part * watts if watts else None
        return part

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
        if alc > LIMIT:
            self._set(self.gain * (0.5 if alc > 0.3 else 0.7 if alc > 0.1 else 0.84), now)
            if self.key in self._tops:
                self._tried[self.key] = self._conditions()
            self._tops[self.key], self._steps = self.gain, []
        elif alc < 0.005 and self._steady:
            self._up(power, now)
        return self.gain

    def _conditions(self):
        return self._goal(), (self.rig.state.get("rear") or {}).get("gain")

    def _up(self, power, now):
        goal, top = self._goal(), self._tops.get(self.key, HIGHEST)
        if power and goal and power >= goal * ENOUGH:
            self._steps = []
            return
        if self.gain * 1.01 >= top:
            # The ALC has moved here before. If the power is far too low there is one more careful step in each
            # transmission, until the ALC moves again: then only something else at the radio is a reason to try.
            if not (power and goal and power < goal * WEAK) or self._again or self._tried.get(self.key) == self._conditions():
                return
            self._again, self._steps = True, []
            top = self._tops[self.key] = top * STEP
        if not power:
            top = min(top, BLIND)
        # Four steps louder and not more power: this radio is at its end without showing any ALC.
        self._steps = [*self._steps[-4:], (self.gain, power)]
        if len(self._steps) == 5 and power and power <= (self._steps[0][1] or 0) * 1.05:
            self._tops[self.key] = self._steps[0][0]
            self._steps = []
            self._set(self._tops[self.key], now)
        elif self.gain * 1.01 < top:
            step = BIG if power and goal and power < goal * 0.4 else STEP
            if power and goal:  # the power grows with the square of the level
                step = max(1.02, min(step, math.sqrt(goal * ENOUGH * 1.05 / power)))
            self._set(min(self.gain * step, top), now)

    def end(self):
        if self._measured and self.levels().get(self.key) != self.gain:
            self._save({**self.levels(), self.key: self.gain})

    def _save(self, levels):
        self.config["ft"] = {**self.config["ft"], "found": levels}
        self.config.save()
