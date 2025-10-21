from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

# Define the scope (Google Sheets + Drive access)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

# Load credentials
creds = Credentials.from_service_account_file("credentials.json", scopes=SCOPES)

# Connect to Google Sheets API
service = build("sheets", "v4", credentials=creds)

# 👉 Replace this with the ID of one of your new test Google Sheets
SPREADSHEET_ID = "1hlveMMB30pV2ebVmBRuDucByx0d8E61r"
RANGE_NAME = "A1:C5"  # first few rows

# Call the API
sheet = service.spreadsheets()
result = sheet.values().get(spreadsheetId=SPREADSHEET_ID, range=RANGE_NAME).execute()
values = result.get("values", [])

if not values:
    print("No data found.")
else:
    print("First rows from your sheet:")
    for row in values:
        print(row)
