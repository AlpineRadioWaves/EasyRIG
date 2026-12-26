import asyncio


async def end(*tasks):
    """Cancel tasks and wait until they are really over.

    Before Python 3.12 asyncio.wait_for can swallow a cancellation that arrives together
    with its result, so asking once is not enough.
    """
    left = {t for t in tasks if t}
    while left:
        for task in left:
            task.cancel()
        _, left = await asyncio.wait(left, timeout=0.5)
    await asyncio.gather(*(t for t in tasks if t), return_exceptions=True)
