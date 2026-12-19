"""Retry with exponential backoff and full jitter."""
import functools
import random
import time

from .errors import TransientError


def retry(max_attempts=4, base_delay=0.5, max_delay=8.0, retry_on=(TransientError,),
          sleep=time.sleep, rng=random.random, on_retry=None):
    """Decorator: retry `retry_on` exceptions up to max_attempts total tries.

    Delay before attempt n (n>=2) = rng() * min(max_delay, base_delay * 2**(n-2)).
    `sleep`, `rng` and `on_retry(attempt, exc, delay)` are injectable for tests and logging.
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            attempt = 1
            while True:
                try:
                    return fn(*args, **kwargs)
                except retry_on as exc:
                    if attempt >= max_attempts:
                        raise
                    delay = rng() * min(max_delay, base_delay * (2 ** (attempt - 1)))
                    if on_retry:
                        on_retry(attempt, exc, delay)
                    sleep(delay)
                    attempt += 1
        return wrapper
    return decorator
