import gspread
from google.oauth2.service_account import Credentials

HEADERS = ['MC Number', 'USDOT Number', 'Legal Name', 'Address', 'Phone Number', 'Email', 'Officer(s)']

# Initialize credentials and connect to the sheet
def connect_to_google_sheet(creds_file, sheet_id):
    # Define the scope
    scope = ["https://www.googleapis.com/auth/spreadsheets",
    'https://www.googleapis.com/auth/drive']
    creds = Credentials.from_service_account_file(creds_file, scopes=scope)
    client = gspread.authorize(creds)

    # Open the Google Sheet by ID
    sheet = client.open_by_key(sheet_id)
    return sheet

# Read the MC numbers already in the sheet (column A), for resume/dedupe
def get_existing_mcs(sheet, sheet_name):
    worksheet = sheet.worksheet(sheet_name)
    mcs = set()
    for value in worksheet.col_values(1)[1:]:  # skip header
        value = value.strip().replace(',', '')
        if value.isdigit():
            mcs.add(int(value))
    return mcs


# Function to insert data into the next available row
def insert_data(sheet, sheet_name, data):
    worksheet = sheet.worksheet(sheet_name)  # Select the worksheet by name
    rows = worksheet.get_all_values()
    if not rows:
        worksheet.append_row(HEADERS)
        rows = [HEADERS]
    for col, header in enumerate(HEADERS, start=1):
        current = rows[0][col - 1] if col - 1 < len(rows[0]) else ''
        if not current.strip():
            worksheet.update_cell(1, col, header)
    worksheet.append_row(data)

# Fill any blank header cell in row 1 (A-G); used once at startup by the batch writer
def ensure_headers(sheet, sheet_name):
    worksheet = sheet.worksheet(sheet_name)
    first_row = worksheet.row_values(1)
    for col, header in enumerate(HEADERS, start=1):
        current = first_row[col - 1] if col - 1 < len(first_row) else ''
        if not current.strip():
            worksheet.update_cell(1, col, header)


# Append many rows with a single API call (keeps the writer under Google's write quota)
def insert_rows(sheet, sheet_name, rows):
    if rows:
        sheet.worksheet(sheet_name).append_rows(rows)


# Example usage
# creds_file = 'creds.json'  # Replace with your JSON file path
# sheet_id = '1qPrUzboa7MI8Ixhi9SA4FIxG1u7AYWw76RMEXTC0wHk'  # Replace with your Google Sheet ID
# sheet_name = 'Sheet1'  # Replace with your sheet name
# data = ["value1", "value2", "value3"]  # Replace with your list of strings

# Connect to Google Sheet and insert data
# sheet = connect_to_google_sheet(creds_file, sheet_id)
# insert_data(sheet, sheet_name, data)
