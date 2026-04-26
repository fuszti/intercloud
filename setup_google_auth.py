#!/usr/bin/env python3
"""
One-time Google Drive OAuth2 setup.

Run this LOCALLY (not inside the container) before deploying:

    pip install google-auth-oauthlib
    python3 setup_google_auth.py

Prerequisites:
  1. Create a Google Cloud project and enable the Google Drive API.
  2. Create an OAuth2 client (type: Desktop app) and download client_secrets.json.
  3. Place client_secrets.json in the same directory as this script.

The script will open your browser, ask you to authorize access to Google Drive,
then print the three environment variables to paste into Coolify.
"""

import json
import sys
from pathlib import Path

try:
    from google_auth_oauthlib.flow import InstalledAppFlow
except ImportError:
    print("ERROR: google-auth-oauthlib not installed.")
    print("Run: pip install google-auth-oauthlib")
    sys.exit(1)

SCOPES = ["https://www.googleapis.com/auth/drive"]
SECRETS_FILE = Path("client_secrets.json")

if not SECRETS_FILE.exists():
    print("ERROR: client_secrets.json not found in current directory.")
    print("Download it from Google Cloud Console → APIs & Services → Credentials.")
    sys.exit(1)

print("Opening browser for Google authorization…")
flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS_FILE), SCOPES)
creds = flow.run_local_server(port=0)

print("\n" + "=" * 60)
print("Authorization successful! Add these to Coolify environment variables:")
print("=" * 60)
print(f"GOOGLE_CLIENT_ID={creds.client_id}")
print(f"GOOGLE_CLIENT_SECRET={creds.client_secret}")
print(f"GOOGLE_REFRESH_TOKEN={creds.refresh_token}")
print("=" * 60)
print("\nKeep these values secret. Do not commit them to git.")
