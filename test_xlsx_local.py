import os
import tempfile

from openpyxl import load_workbook

from xlsx_local import append_to_excel, HEADERS


class TestAppendToExcel:
    """Test append_to_excel with real temp files — no mocks needed."""

    def _read_rows(self, path):
        wb = load_workbook(path)
        ws = wb.active
        return [list(row) for row in ws.iter_rows(values_only=True)]

    def test_creates_file_with_headers_and_data(self, tmp_path):
        path = str(tmp_path / 'test.xlsx')
        data = ['MC1', 'DOT1', 'Acme Inc', '123 St', '555-0100', 'a@b.com', 'John Doe']
        append_to_excel(path, data)

        rows = self._read_rows(path)
        assert rows[0] == HEADERS
        assert rows[1] == data

    def test_appends_multiple_rows(self, tmp_path):
        path = str(tmp_path / 'test.xlsx')
        append_to_excel(path, ['MC1', 'DOT1', 'A', 'Addr1', 'P1', 'E1', 'Off1'])
        append_to_excel(path, ['MC2', 'DOT2', 'B', 'Addr2', 'P2', 'E2', 'Off2'])
        append_to_excel(path, ['MC3', 'DOT3', 'C', 'Addr3', 'P3', 'E3', 'Off3'])

        rows = self._read_rows(path)
        assert len(rows) == 4  # header + 3 data rows
        assert rows[1][0] == 'MC1'
        assert rows[3][0] == 'MC3'

    def test_empty_officer_column(self, tmp_path):
        path = str(tmp_path / 'test.xlsx')
        data = ['MC1', 'DOT1', 'A', 'Addr', 'Phone', 'Email', '']
        append_to_excel(path, data)

        rows = self._read_rows(path)
        # openpyxl stores empty strings as None when read back
        expected = ['MC1', 'DOT1', 'A', 'Addr', 'Phone', 'Email', None]
        assert rows[1] == expected

    def test_existing_file_with_fewer_columns(self, tmp_path):
        """If the existing file has fewer header columns, data still appends."""
        path = str(tmp_path / 'test.xlsx')
        # Create a file with only 3 headers manually
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(['A', 'B', 'C'])
        ws.append(['v1', 'v2', 'v3'])
        wb.save(path)

        # Now append with full HEADERS — file exists so headers won't be re-written
        append_to_excel(path, ['MC1', 'DOT1', 'Name', 'Addr', 'P', 'E', 'Off'])
        rows = self._read_rows(path)
        # Original rows preserved + new row appended; openpyxl pads short rows with None
        assert rows[0][:3] == ['A', 'B', 'C']
        assert rows[1][:3] == ['v1', 'v2', 'v3']
        assert rows[2] == ['MC1', 'DOT1', 'Name', 'Addr', 'P', 'E', 'Off']

    def test_custom_headers(self, tmp_path):
        path = str(tmp_path / 'test.xlsx')
        custom = ['Col1', 'Col2']
        append_to_excel(path, ['val1', 'val2'], headers=custom)

        rows = self._read_rows(path)
        assert rows[0] == custom
        assert rows[1] == ['val1', 'val2']

    def test_tilde_expansion(self, tmp_path):
        """~ in path should be expanded."""
        path = '~/test_safer_bot_expansion.xlsx'
        try:
            append_to_excel(path, ['MC1', 'DOT1', 'A', 'Addr', 'P', 'E', 'Off'])
            expanded = os.path.expanduser(path)
            assert os.path.exists(expanded)
            rows = self._read_rows(expanded)
            assert rows[1][0] == 'MC1'
        finally:
            expanded = os.path.expanduser(path)
            if os.path.exists(expanded):
                os.remove(expanded)
            lock = expanded + '.lock'
            if os.path.exists(lock):
                os.remove(lock)

    def test_lock_file_created(self, tmp_path):
        path = str(tmp_path / 'test.xlsx')
        append_to_excel(path, ['a', 'b', 'c', 'd', 'e', 'f', 'g'])
        assert os.path.exists(path + '.lock')


class TestGetExistingMcs:
    def test_missing_file_is_empty(self, tmp_path):
        from xlsx_local import get_existing_mcs
        assert get_existing_mcs(str(tmp_path / 'none.xlsx')) == set()

    def test_reads_mc_column_skipping_header(self, tmp_path):
        from xlsx_local import get_existing_mcs
        path = str(tmp_path / 'x.xlsx')
        append_to_excel(path, [1425445, '3865099', 'A', 'addr', '1', 'e', 'o'])
        append_to_excel(path, ['1425452', '3883388', 'B', 'addr', '1', 'e', 'o'])
        assert get_existing_mcs(path) == {1425445, 1425452}
