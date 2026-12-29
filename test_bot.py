from unittest.mock import patch, MagicMock

import pytest

from bot import _browser_preference, create_driver


class TestBrowserPreference:
    """Test browser preference ordering by OS."""

    @patch('bot.platform.system', return_value='Windows')
    def test_windows_preference(self, _):
        assert _browser_preference() == ['edge', 'chrome', 'firefox']

    @patch('bot.platform.system', return_value='Darwin')
    def test_macos_preference(self, _):
        assert _browser_preference() == ['chrome', 'edge', 'firefox']

    @patch('bot.platform.system', return_value='Linux')
    def test_linux_preference(self, _):
        assert _browser_preference() == ['chrome', 'firefox', 'edge']

    @patch('bot.platform.system', return_value='FreeBSD')
    def test_unknown_os_defaults_to_linux_order(self, _):
        assert _browser_preference() == ['chrome', 'firefox', 'edge']


class TestCreateDriver:
    """Test create_driver selects browsers and handles failures."""

    @patch('bot._browser_preference', return_value=['chrome', 'firefox', 'edge'])
    @patch('bot.webdriver')
    def test_returns_first_working_browser(self, mock_webdriver, _):
        mock_webdriver.Chrome.return_value = 'chrome-driver'
        result = create_driver()
        assert result == 'chrome-driver'

    @patch('bot._browser_preference', return_value=['chrome', 'firefox', 'edge'])
    @patch('bot.webdriver')
    def test_skips_failing_browsers(self, mock_webdriver, _):
        mock_webdriver.Chrome.side_effect = RuntimeError('no chrome')
        mock_webdriver.Firefox.return_value = 'firefox-driver'
        result = create_driver()
        assert result == 'firefox-driver'

    @patch('bot._browser_preference', return_value=['chrome', 'edge', 'firefox'])
    @patch('bot.webdriver')
    def test_raises_if_all_fail(self, mock_webdriver, _):
        mock_webdriver.Chrome.side_effect = RuntimeError('no chrome')
        mock_webdriver.Edge.side_effect = RuntimeError('no edge')
        mock_webdriver.Firefox.side_effect = RuntimeError('no firefox')
        with pytest.raises(RuntimeError, match='No supported browser'):
            create_driver()


class TestMainInputParsing:
    """Test main() input parsing logic by patching input + scrape_mc_range."""

    @patch('bot.scrape_mc_range')
    @patch('bot.input', return_value='100-200')
    def test_valid_range_calls_scrape(self, mock_input, mock_scrape):
        from bot import main
        main([])
        mock_scrape.assert_called_once_with(100, 200, workers=None, retry_failed=False)

    @patch('bot.scrape_mc_range')
    @patch('bot.input', side_effect=['bad', '100-200'])
    def test_invalid_format_retries(self, mock_input, mock_scrape):
        from bot import main
        main([])
        assert mock_input.call_count == 2
        mock_scrape.assert_called_once_with(100, 200, workers=None, retry_failed=False)

    @patch('bot.scrape_mc_range')
    @patch('bot.input', side_effect=['200-100', '100-200'])
    def test_reversed_range_retries(self, mock_input, mock_scrape):
        from bot import main
        main([])
        assert mock_input.call_count == 2
        mock_scrape.assert_called_once_with(100, 200, workers=None, retry_failed=False)

    @patch('bot.scrape_mc_range')
    @patch('bot.input', return_value='500-500')
    def test_single_mc_range(self, mock_input, mock_scrape):
        from bot import main
        main([])
        mock_scrape.assert_called_once_with(500, 500, workers=None, retry_failed=False)


class TestScraperConfig:
    """Test module-level config reads from env vars."""

    def test_default_output_mode(self):
        import os
        # The module sets output_mode at import time; verify it's in valid set
        from bot import output_mode
        assert output_mode in ('google', 'local', 'both')

    def test_step_delay_is_float(self):
        from bot import step_delay
        assert isinstance(step_delay, float)

    def test_mc_delay_is_float(self):
        from bot import mc_delay
        assert isinstance(mc_delay, float)


class TestCliFlags:
    """Test --range / --workers / --retry-failed handling."""

    @patch('bot.scrape_mc_range')
    @patch('bot.input')
    def test_range_flag_skips_prompt(self, mock_input, mock_scrape):
        from bot import main
        main(['--range', '1425443-1425500'])
        mock_input.assert_not_called()
        mock_scrape.assert_called_once_with(1425443, 1425500, workers=None, retry_failed=False)

    @patch('bot.scrape_mc_range')
    def test_workers_and_retry_failed_flags_are_passed_through(self, mock_scrape):
        from bot import main
        main(['--range', '10-20', '--workers', '3', '--retry-failed'])
        mock_scrape.assert_called_once_with(10, 20, workers=3, retry_failed=True)

    @patch('bot.scrape_mc_range')
    @patch('bot.input', return_value='7-9')
    def test_flags_without_range_still_prompt(self, mock_input, mock_scrape):
        from bot import main
        main(['--workers', '2'])
        mock_input.assert_called_once()
        mock_scrape.assert_called_once_with(7, 9, workers=2, retry_failed=False)

    @pytest.mark.parametrize('bad', ['abc', '200-100', '5', '1-2-3', '-5-10'])
    @patch('bot.scrape_mc_range')
    def test_invalid_range_flag_exits_with_error(self, mock_scrape, bad):
        from bot import main
        with pytest.raises(SystemExit) as exc:
            main(['--range', bad])
        assert exc.value.code == 2
        mock_scrape.assert_not_called()

    @pytest.mark.parametrize('bad', ['0', '-1'])
    @patch('bot.scrape_mc_range')
    def test_workers_must_be_positive(self, mock_scrape, bad):
        from bot import main
        with pytest.raises(SystemExit):
            main(['--range', '1-2', '--workers', bad])
        mock_scrape.assert_not_called()

    @patch('bot.run_range')
    def test_scrape_mc_range_forwards_options(self, mock_run):
        from bot import scrape_mc_range
        scrape_mc_range(1, 5, workers=4, retry_failed=True)
        mock_run.assert_called_once_with(1, 5, workers=4, retry_failed=True)
