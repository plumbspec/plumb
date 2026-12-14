"""A production package whose shapes are the ones two Python instruments could disagree about
(``dev07-1-3-sr18``): generators suspended and resumed across a door, an exception leaving through
one, doors inside doors, recursion, a thread the work starts and a task it queues."""

import threading
from concurrent.futures import ThreadPoolExecutor


def door(n):
    """The declared entry point."""
    return sum(_steps(n)) + _inner(n)


def inner_door(n):
    """A second declared entry point, reached through the first."""
    return _leaf(n)


def _inner(n):
    return inner_door(n) if n else 0


def _leaf(n):
    return n * 2


def _steps(n):
    for i in range(n):
        yield _leaf(i)


def recurse(n):
    return 0 if n <= 0 else 1 + recurse(n - 1)


def failing_door(n):
    """An entry point the work leaves by raising."""
    _leaf(n)
    raise ValueError(n)


def door_yielding(n):
    """An entry point that is itself a generator, so it suspends and resumes."""
    for i in range(n):
        yield _leaf(i)


def drains(steps):
    """An entry point that drains a generator made outside it."""
    return sum(steps)


def outside(n):
    """Production code no entry point reaches."""
    return _leaf(n) + 1


def starts_a_thread(n):
    out = []
    t = threading.Thread(target=lambda: out.append(door(n)))
    t.start()
    t.join()
    return out[0]


def queues_a_task(pool, n):
    return pool.submit(door, n).result()
