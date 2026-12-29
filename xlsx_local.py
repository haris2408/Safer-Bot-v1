import os

from filelock import FileLock
from openpyxl import Workbook, load_workbook

HEADERS = ['MC Number', 'USDOT Number', 'Legal Name', 'Address', 'Phone Number', 'Email', 'Officer(s)']


def append_to_excel(path, data, headers=None):
    if headers is None:
        headers = HEADERS
    path = os.path.expanduser(path)
    lock = FileLock(path + '.lock')
    with lock:
        if os.path.exists(path):
            wb = load_workbook(path)
            ws = wb.active
        else:
            wb = Workbook()
            ws = wb.active
            ws.append(headers)
        ws.append(data)
        wb.save(path)

def get_existing_mcs(path):
    """MC numbers (column A) already in the local workbook; empty if it does not exist yet."""
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        return set()
    with FileLock(path + '.lock'):
        ws = load_workbook(path, read_only=True).active
        values = [row[0] for row in ws.iter_rows(min_row=2, max_col=1, values_only=True) if row]
    mcs = set()
    for value in values:
        text = str(value).strip().replace(',', '') if value is not None else ''
        if text.isdigit():
            mcs.add(int(text))
    return mcs
