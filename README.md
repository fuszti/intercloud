# InterCloud

Personal iCloud Drive ↔ Google Drive bidirectional sync, self-hosted on Coolify.

## Features

- Two-way sync between arbitrary iCloud Drive and Google Drive folders
- Web UI to browse and select folder pairs from both providers
- Background sync on a configurable interval
- Latest-wins conflict resolution
- iCloud 2FA handled via a web form on first launch (session persisted)
- All credentials via environment variables (Coolify-compatible)

## One-time setup

### 1. Google Drive tokens

On your **local machine** (not the server):

```bash
pip install google-auth-oauthlib
python3 setup_google_auth.py
```

Prerequisites:
1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project, enable the **Google Drive API**
3. Create an OAuth2 client → type **Desktop app**
4. Download `client_secrets.json` to the repo root
5. Run the script — your browser opens, grant access, copy the three printed env vars

### 2. iCloud App-Specific Password

1. Sign into [appleid.apple.com](https://appleid.apple.com)
2. Security → App-Specific Passwords → Generate → label it "InterCloud"
3. Use this as `ICLOUD_PASSWORD` (not your main Apple ID password)

### 3. App secret key

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

## Coolify deployment

1. Add the repo to Coolify, build pack: **Dockerfile**
2. Port: **8000**
3. Add a persistent volume: `/data` → `intercloud-data`
4. Set environment variables (see `.env.example`):

```
ICLOUD_EMAIL=you@icloud.com
ICLOUD_PASSWORD=xxxx-xxxx-xxxx-xxxx
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
GOOGLE_REFRESH_TOKEN=...
SYNC_INTERVAL_MINUTES=15
APP_SECRET_KEY=<generated above>
DATA_DIR=/data
```

5. Deploy. Visit the app URL.
6. On first visit you'll be redirected to the iCloud 2FA form — enter the code Apple sends to your device.
7. Use the **+ Add Pair** button to select folders on each side.
8. Click **Sync Now** or wait for the scheduled run.

## Local development

```bash
cp .env.example .env
# fill in .env
docker compose up --build
```

Visit `http://localhost:8000`.
