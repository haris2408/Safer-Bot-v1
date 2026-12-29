from unittest.mock import patch, MagicMock

from gsheets import insert_data, connect_to_google_sheet, HEADERS


class TestInsertData:
    """Test insert_data logic with mocked worksheet."""

    def _make_mock_sheet(self, existing_rows=None):
        """Create a mock sheet whose worksheet.get_all_values() returns existing_rows."""
        mock_sheet = MagicMock()
        mock_ws = MagicMock()
        mock_sheet.worksheet.return_value = mock_ws
        if existing_rows is None:
            mock_ws.get_all_values.return_value = []
        else:
            mock_ws.get_all_values.return_value = existing_rows
        return mock_sheet, mock_ws

    def test_insert_data_appends_row(self):
        mock_sheet, mock_ws = self._make_mock_sheet(existing_rows=[HEADERS])
        data = ['MC1', 'DOT1', 'Acme', '123 St', '555', 'a@b.com', 'John']
        insert_data(mock_sheet, 'Sheet1', data)

        mock_ws.append_row.assert_called_once_with(data)

    def test_insert_data_creates_headers_when_empty_sheet(self):
        mock_sheet, mock_ws = self._make_mock_sheet(existing_rows=[])
        data = ['MC1', 'DOT1', 'Acme', '123 St', '555', 'a@b.com', 'John']
        insert_data(mock_sheet, 'Sheet1', data)

        # Should have called append_row twice: once for headers, once for data
        assert mock_ws.append_row.call_count == 2
        calls = mock_ws.append_row.call_args_list
        assert calls[0][0][0] == HEADERS
        assert calls[1][0][0] == data

    def test_insert_data_extends_headers_when_shorter(self):
        """If existing header row has fewer columns, missing headers are added."""
        short_headers = ['MC Number', 'USDOT Number']
        mock_sheet, mock_ws = self._make_mock_sheet(existing_rows=[short_headers])
        data = ['MC1', 'DOT1', 'Acme', '123 St', '555', 'a@b.com', 'John']
        insert_data(mock_sheet, 'Sheet1', data)

        # Should update cells for missing headers, then append data
        assert mock_ws.update_cell.call_count == len(HEADERS) - len(short_headers)
        mock_ws.append_row.assert_called_once_with(data)

    def test_insert_data_selects_correct_worksheet(self):
        mock_sheet, mock_ws = self._make_mock_sheet(existing_rows=[HEADERS])
        insert_data(mock_sheet, 'MySheet', ['a'] * 7)
        mock_sheet.worksheet.assert_called_once_with('MySheet')

    def test_insert_data_no_header_update_when_headers_match(self):
        mock_sheet, mock_ws = self._make_mock_sheet(existing_rows=[HEADERS])
        insert_data(mock_sheet, 'Sheet1', ['a'] * 7)

        # No update_cell calls since headers already match
        mock_ws.update_cell.assert_not_called()


class TestConnectToGoogleSheet:
    """Test connect_to_google_sheet with mocked gspread + credentials."""

    @patch('gsheets.Credentials')
    @patch('gsheets.gspread')
    def test_connects_and_returns_sheet(self, mock_gspread, mock_creds_cls):
        mock_creds = MagicMock()
        mock_creds_cls.from_service_account_file.return_value = mock_creds
        mock_client = MagicMock()
        mock_gspread.authorize.return_value = mock_client
        mock_sheet = MagicMock()
        mock_client.open_by_key.return_value = mock_sheet

        result = connect_to_google_sheet('creds.json', 'sheet-id-123')

        assert result == mock_sheet
        mock_creds_cls.from_service_account_file.assert_called_once()
        mock_gspread.authorize.assert_called_once_with(mock_creds)
        mock_client.open_by_key.assert_called_once_with('sheet-id-123')

    @patch('gsheets.Credentials')
    @patch('gsheets.gspread')
    def test_credentials_use_correct_scopes(self, mock_gspread, mock_creds_cls):
        mock_creds_cls.from_service_account_file.return_value = MagicMock()
        mock_gspread.authorize.return_value = MagicMock()

        connect_to_google_sheet('my_creds.json', 'sid')

        scopes = mock_creds_cls.from_service_account_file.call_args[1]['scopes']
        assert 'https://www.googleapis.com/auth/spreadsheets' in scopes
        assert 'https://www.googleapis.com/auth/drive' in scopes


class TestGetExistingMcs:
    def test_reads_numeric_mcs_and_skips_header_and_junk(self):
        from gsheets import get_existing_mcs
        mock_sheet = MagicMock()
        mock_ws = MagicMock()
        mock_sheet.worksheet.return_value = mock_ws
        mock_ws.col_values.return_value = ['MC Number', '1425443', ' 1,425,445 ', '', 'abc', '1425443']
        assert get_existing_mcs(mock_sheet, 'Sheet1') == {1425443, 1425445}
        mock_sheet.worksheet.assert_called_once_with('Sheet1')

    def test_empty_sheet(self):
        from gsheets import get_existing_mcs
        mock_sheet = MagicMock()
        mock_sheet.worksheet.return_value.col_values.return_value = []
        assert get_existing_mcs(mock_sheet, 'Sheet1') == set()
