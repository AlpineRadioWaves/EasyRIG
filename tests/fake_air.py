"""A radio channel in software: what one station sends, the other one hears, with noise."""

import array
import asyncio
import random
import time

RATE, CHUNK = 16000, 640


class Air:
    def __init__(self, noise=300):
        self.stations, self.rnd = [], random.Random(5)
        self.noise = [self.rnd.gauss(0, noise) for _ in range(9973)]

    async def run(self):
        begun, count = time.time(), 0
        while True:
            count += 1
            now = begun + count * CHUNK / RATE
            await asyncio.sleep(max(0, now - time.time()))
            for hears in self.stations:
                at = self.rnd.randrange(len(self.noise) - CHUNK)
                mix = self.noise[at:at + CHUNK]
                for sends in self.stations:
                    if sends is not hears and sends.began:
                        first = int((now - CHUNK / RATE - sends.began) * RATE)
                        for i, v in enumerate(sends.sent[max(0, first):max(0, first + CHUNK)]):
                            mix[i] += v * 0.1
                data = array.array("h", [int(max(-32000, min(32000, v))) for v in mix]).tobytes()
                for queue in hears.queues:
                    queue.put_nowait((1, data))


class Station:
    """Stands for the sound card and tx.py of one EasyRIG."""

    device = "plughw:CARD=None,DEV=0"

    def __init__(self, air):
        self.queues, self.sent, self.began, self.who, self.scene, self.refuse = set(), array.array("h"), 0, None, None, ""
        self.count = 0
        air.stations.append(self)

    def listen(self):
        queue = asyncio.Queue()
        self.queues.add(queue)
        return queue

    async def leave(self, queue):
        self.queues.discard(queue)

    def refusal(self, data=False):
        return self.refuse

    async def press(self, who, user, data=False):
        await asyncio.sleep(0.15)  # as long as the radio needs
        if not self.refuse:
            self.who, self.sent, self.began, self.count = who, array.array("h"), 0, self.count + 1
        return self.refuse

    def audio(self, who, data):
        self.began = self.began or time.time() + 0.08
        self.sent.frombytes(data)

    async def release(self, who=None, **_):
        self.who, self.began = None, 0
