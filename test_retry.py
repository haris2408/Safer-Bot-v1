import threading
from unittest.mock import MagicMock

import pytest
import requests
from gspread.exceptions import APIError
from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchElementException,
    NoSuchWindowException,
    TimeoutException,
    WebDriverException,
)

from retry import (
    PermanentError,
    Stopped,
    backoff_delay,
    is_dead_driver,
    is_retryable,
    with_retries,
)


def _api_error(status):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = {'error': {'code': status, 'message': 'x', 'status': 'X'}}
    response.text = 'x'
    return APIError(response)


def _http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


class TestBackoffDelay:
    def test_exponential_without_jitter(self):
        assert [backoff_delay(n, 2, 60, jitter=False) for n in range(1, 7)] == [2, 4, 8, 16, 32, 60]

    def test_cap_applies(self):
        assert backoff_delay(10, 2, 60, jitter=False) == 60

    def test_jitter_range(self):
        assert backoff_delay(3, 2, 60, jitter=True, rng=lambda: 0.0) == 4
        assert backoff_delay(3, 2, 60, jitter=True, rng=lambda: 1.0) == 8


class TestClassification:
    def test_selenium_errors_retryable(self):
        assert is_retryable(TimeoutException())
        assert is_retryable(NoSuchElementException())
        assert is_retryable(NoSuchWindowException())

    def test_network_errors_retryable(self):
        assert is_retryable(requests.ConnectionError())
        assert is_retryable(requests.Timeout())
        assert is_retryable(ConnectionResetError())

    def test_http_status_classification(self):
        assert is_retryable(_http_error(429))
        assert is_retryable(_http_error(503))
        assert not is_retryable(_http_error(403))
        assert not is_retryable(_http_error(404))

    def test_google_api_status_classification(self):
        assert is_retryable(_api_error(429))
        assert is_retryable(_api_error(500))
        assert not is_retryable(_api_error(404))

    def test_permanent_and_unknown_not_retryable(self):
        assert not is_retryable(PermanentError('inactive'))
        assert not is_retryable(Stopped())
        assert not is_retryable(ValueError('bug'))

    def test_dead_driver_detection(self):
        assert is_dead_driver(NoSuchWindowException())
        assert is_dead_driver(InvalidSessionIdException())
        assert is_dead_driver(WebDriverException('chrome not reachable'))
        assert not is_dead_driver(TimeoutException())
        assert not is_dead_driver(ValueError('x'))


class TestWithRetries:
    def test_returns_first_success(self):
        sleeps = []
        assert with_retries(lambda: 'ok', sleep=sleeps.append) == 'ok'
        assert sleeps == []

    def test_retries_then_succeeds_with_backoff(self):
        calls = {'n': 0}

        def flaky():
            calls['n'] += 1
            if calls['n'] < 3:
                raise TimeoutException('slow')
            return 'ok'

        sleeps = []
        assert with_retries(flaky, attempts=5, jitter=False, sleep=sleeps.append) == 'ok'
        assert calls['n'] == 3
        assert sleeps == [2, 4]

    def test_raises_last_error_after_all_attempts(self):
        calls = {'n': 0}

        def always_fails():
            calls['n'] += 1
            raise TimeoutException(f'try {calls["n"]}')

        sleeps = []
        with pytest.raises(TimeoutException):
            with_retries(always_fails, attempts=5, jitter=False, sleep=sleeps.append)
        assert calls['n'] == 5
        assert sleeps == [2, 4, 8, 16]

    def test_non_retryable_raised_immediately(self):
        calls = {'n': 0}

        def permanent():
            calls['n'] += 1
            raise PermanentError('inactive')

        with pytest.raises(PermanentError):
            with_retries(permanent, sleep=lambda d: None)
        assert calls['n'] == 1

    def test_on_retry_hook_receives_error_attempt_and_delay(self):
        seen = []

        def flaky():
            if len(seen) < 1:
                raise NoSuchWindowException('gone')
            return 'ok'

        with_retries(
            flaky,
            jitter=False,
            sleep=lambda d: None,
            on_retry=lambda exc, attempt, delay: seen.append((type(exc).__name__, attempt, delay)),
        )
        assert seen == [('NoSuchWindowException', 1, 2)]

    def test_stop_before_attempt_raises_stopped(self):
        stop = threading.Event()
        stop.set()
        calls = {'n': 0}
        with pytest.raises(Stopped):
            with_retries(lambda: calls.update(n=1), stop=stop)
        assert calls['n'] == 0

    def test_stop_during_backoff_raises_stopped(self):
        stop = threading.Event()

        def fails_and_stops():
            stop.set()
            raise TimeoutException('slow')

        with pytest.raises(Stopped):
            with_retries(fails_and_stops, attempts=3, base=0.01, stop=stop)

    def test_invalid_attempts(self):
        with pytest.raises(ValueError):
            with_retries(lambda: 1, attempts=0)


class TestUrllib3ConnectionErrors:
    """A killed/crashed chromedriver surfaces as urllib3 errors; they must retry and recreate the driver."""

    def test_max_retry_error_is_retryable_and_dead_driver(self):
        from urllib3.exceptions import MaxRetryError
        exc = MaxRetryError(None, '/session/abc/url')
        assert is_retryable(exc)
        assert is_dead_driver(exc)

    def test_protocol_error_is_retryable_and_dead_driver(self):
        from urllib3.exceptions import ProtocolError
        exc = ProtocolError('Connection aborted.')
        assert is_retryable(exc)
        assert is_dead_driver(exc)

    def test_requests_errors_are_not_dead_driver(self):
        assert not is_dead_driver(requests.ConnectionError())
