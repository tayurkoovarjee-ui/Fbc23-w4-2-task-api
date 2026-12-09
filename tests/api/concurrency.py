"""Sending requests at the same moment, and checking that it really happened."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor


def fire_together(calls: list[Callable]) -> list:
    """Run every call in its own thread and release them all at once.

    Each thread gets ready and then waits at a barrier. Only when the last thread has arrived do
    they all go, so the requests leave together instead of one after another as the threads start.
    Returns each call's result, in the order the calls were given."""
    barrier = threading.Barrier(len(calls))

    def run(call):
        barrier.wait()
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(run, call) for call in calls]
        return [future.result() for future in futures]
