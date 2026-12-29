"""Auto-Level: finds the level for sending FT8, FT4, FT2 and PSK at which the ALC of the radio stays quiet.

While something is sent, the ALC is looked at again and again. Above LIMIT the level goes down at once, as long as the
ALC says nothing it goes up in small steps. What was found is kept for each band, because it differs.
"""

import array
import time

LIMIT = 0.03  # more than this the ALC must not show
FIRST = 0.1  # the level on a band that is not known yet
LOWEST, HIGHEST = 0.01, 1.0  # -40 dB, as far as the slider goes
BLIND = 0.5  # as far as it goes if the radio shows no power
WAIT = 0.6  # seconds until a change has gone through the sound card and the radio
STEP, SMALL = 1.12, 1.04  # 1 dB, and close to the end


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
        self._ceiling, self._until, self._mark, self._steps, self._measured = HIGHEST, 0.0, None, [], False
        self._known = False

    def possible(self):
        return "ALC" in (self.rig.caps or {}).get("meters", [])

    def active(self):
        return bool(self.config["ft"].get("level_auto", True)) and self.possible()

    def levels(self):
        return self.config["ft"].get("levels") or {}

    def begin(self, kind):
        """kind: ft or psk. A transmission starts."""
        self.key = "%s %s" % (self.rig.state["band"], kind)
        self.gain = self.levels().get(self.key, FIRST)
        self._known = self.key in self.levels()
        self._ceiling, self._steps, self._measured = HIGHEST, [], False
        self._wait(time.monotonic())

    def _wait(self, now):
        self._until, self._mark = now + WAIT, None

    def _set(self, gain, now):
        self.gain = round(max(LOWEST, min(HIGHEST, gain)), 3)
        self._wait(now)
        self.changed({**self.levels(), self.key: self.gain})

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
            quiet = [gain for gain, _ in self._steps if gain < self.gain]  # here the ALC was still silent
            self._ceiling = min(self._ceiling, (self.gain + quiet[-1]) / 2 if quiet else self.gain / 1.02)  # not up to here again
            self._steps = []
            self._set(quiet[-1] if quiet else self.gain * (0.6 if alc > 0.3 else 0.75 if alc > 0.1 else 0.9), now)
        elif alc < 0.005:
            self._up(power, now)
        return self.gain

    def _up(self, power, now):
        top = self._ceiling if power else min(self._ceiling, BLIND)
        # Four steps louder and not more power: this radio is at its end without showing any ALC.
        self._steps = [*self._steps[-4:], (self.gain, power)]
        if len(self._steps) == 5 and power and power <= (self._steps[0][1] or 0) * 1.05:
            self._ceiling = top = self._steps[0][0]
            self._steps = []
            self._set(top, now)
        elif self.gain * 1.01 < top:
            # The power grows with the square of the level. If it does not any more, the ALC is near.
            before = self._steps[-2][1] if len(self._steps) > 1 else None
            near = power < before * 1.15 if before and power else self._known
            self._set(min(self.gain * (SMALL if near else STEP), top), now)

    def end(self):
        if self._measured and self.levels().get(self.key) != self.gain:
            self.config["ft"] = {**self.config["ft"], "levels": {**self.levels(), self.key: self.gain}}
            self.config.save()
