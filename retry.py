import random
import signal
import threading

import requests
from gspread.exceptions import APIError
from urllib3.exceptions import HTTPError as Urllib3Error
from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchWindowException,
    WebDriverException,
)

RETRYABLE_HTTP_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
DEAD_DRIVER_MARKERS = (
    'invalid session id',
    'session deleted',
    'disconnected',
    'not reachable',
    'target window already closed',
    'no such window',
)

stop_event = threading.Event()


class PermanentError(Exception):
    """Raise for conditions that must not be retried."""


class Stopped(Exception):
    """Raised when a shutdown was requested (SIGINT/SIGTERM)."""


def install_signal_handlers(event=None):
    """Make SIGINT/SIGTERM set the stop event so loops can finish cleanly."""
    event = event or stop_event

    def _handler(signum, frame):
        event.set()

    signal.signal(signal.SIGINT, _handler)
    signal.signal(signal.SIGTERM, _handler)


def _status_code(exc):
    response = getattr(exc, 'response', None)
    return getattr(response, 'status_code', None)


def is_dead_driver(exc):
    """True when the browser session/window is gone and the driver must be recreated."""
    if isinstance(exc, (NoSuchWindowException, InvalidSessionIdException)):
        return True
    if isinstance(exc, Urllib3Error):
        # chromedriver/browser connection refused or dropped (process killed or crashed)
        return True
    if isinstance(exc, WebDriverException):
        message = (exc.msg or str(exc)).lower()
        return any(marker in message for marker in DEAD_DRIVER_MARKERS)
    return False


def is_retryable(exc):
    if isinstance(exc, (PermanentError, Stopped)):
        return False
    if isinstance(exc, (APIError, requests.HTTPError)):
        return _status_code(exc) in RETRYABLE_HTTP_STATUS
    if isinstance(exc, requests.RequestException):
        return True
    if isinstance(exc, (WebDriverException, Urllib3Error)):
        return True
    return isinstance(exc, OSError)


def backoff_delay(attempt, base=2.0, cap=60.0, jitter=True, rng=random.random):
    """Delay before retry number `attempt` (1-based): base * 2^(attempt-1), capped, with jitter."""
    delay = min(cap, base * (2 ** (attempt - 1)))
    if jitter:
        delay = delay / 2 + rng() * delay / 2
    return delay


def with_retries(
    fn,
    attempts=5,
    base=2.0,
    cap=60.0,
    jitter=True,
    sleep=None,
    on_retry=None,
    retryable=is_retryable,
    stop=None,
    rng=random.random,
):
    """Call fn() up to `attempts` times with exponential backoff.

    Non-retryable errors and the final failure are re-raised unchanged.
    on_retry(exc, attempt, delay) runs before each sleep (e.g. to recreate a dead driver).
    A requested shutdown raises Stopped instead of sleeping or starting another attempt.
    """
    if attempts < 1:
        raise ValueError('attempts must be >= 1')
    stop = stop or stop_event
    for attempt in range(1, attempts + 1):
        if stop.is_set():
            raise Stopped()
        try:
            return fn()
        except Exception as exc:
            if attempt == attempts or not retryable(exc):
                raise
            delay = backoff_delay(attempt, base, cap, jitter, rng)
            if on_retry:
                on_retry(exc, attempt, delay)
            if sleep is not None:
                sleep(delay)
            elif stop.wait(delay):
                raise Stopped()
