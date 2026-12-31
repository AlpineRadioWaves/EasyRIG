import asyncio
import contextlib
import io
import logging
import time

log = logging.getLogger("easyrig.tasks")
LONGEST = 20  # seconds; nothing may keep the station waiting for longer


def _where(task):
    text = io.StringIO()
    task.print_stack(limit=6, file=text)
    return text.getvalue().strip()


async def end(*tasks):
    """Cancel tasks and wait until they are really over.

    Before Python 3.12 asyncio.wait_for can swallow a cancellation that arrives together
    with its result, so asking once is not enough. A task that never ends is left behind, and the log tells where it was.
    """
    left, until = {t for t in tasks if t}, time.monotonic() + LONGEST
    while left:
        for task in left:
            task.cancel()
        _, left = await asyncio.wait(left, timeout=0.5)
        if left and time.monotonic() > until:
            for task in left:
                log.error("does not end: %s", _where(task))
            break
    await asyncio.gather(*(t for t in tasks if t and t not in left), return_exceptions=True)


async def gone(proc, longest=5):
    """End a program for good and wait for that, but not for ever.

    Process.wait() of Python 3.11 and early 3.12 never returns when some output of the program has not been read.
    """
    if not proc:
        return
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
    until = time.monotonic() + longest
    while proc.returncode is None:
        if time.monotonic() > until:
            log.error("program %s does not end", proc.pid)
            break
        await asyncio.sleep(0.01)
    line = getattr(proc, "_transport", None)  # closes the pipes, too, where something is still waiting
    if line:
        line.close()


async def over(proc, longest):
    """Wait until a program has ended by itself. Raises asyncio.TimeoutError."""
    until = time.monotonic() + longest
    while proc.returncode is None:
        if time.monotonic() > until:
            raise asyncio.TimeoutError
        await asyncio.sleep(0.01)
    return proc.returncode


async def within(work, seconds, what):
    """Do this, but give up waiting after some seconds: somebody else is waiting, too. The log tells where it was. True if it was done."""
    task = asyncio.ensure_future(work)
    try:
        done, _ = await asyncio.wait({task}, timeout=seconds)
    except asyncio.CancelledError:
        task.cancel()
        raise
    if done:
        task.result()
        return True
    log.error("%s takes too long: %s", what, _where(task))
    task.cancel()
    return False
