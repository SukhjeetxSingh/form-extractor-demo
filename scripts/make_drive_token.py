"""Run ONCE on your own PC to let Kaggle write to your Google Drive.
1. console.cloud.google.com: create a project, enable "Google Drive API", create an OAuth client ID of type "Desktop app", download it as client_secrets.json.
2. pip install google-auth-oauthlib
3. python scripts/make_drive_token.py client_secrets.json
4. Copy the printed text into a Kaggle secret called GDRIVE_TOKEN (Add-ons > Secrets). Never put it on GitHub.
"""
import sys
from google_auth_oauthlib.flow import InstalledAppFlow

flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], ["https://www.googleapis.com/auth/drive.file"])
creds = flow.run_local_server(port=0)
print(creds.to_json())
