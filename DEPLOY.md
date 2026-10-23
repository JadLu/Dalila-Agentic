# Deploying Dalila on Railway

One service, one replica, one volume. Sized for ~20 users.

## 1. Push the code
Commit and push this repo to GitHub. `.env`, `data/` and `dist/` are git-ignored, so no
secret leaves your machine.

## 2. Create the service
1. Railway → New Project → Deploy from GitHub repo → pick this repo.
2. `railway.json` already sets the start command and the `/api/health` check. Python is
   pinned to 3.12 by `.python-version`.
3. Keep **one replica** (the conversations live in a single SQLite file).

## 3. Attach a volume
Service → Settings → Volumes → add one, mount path `/data`. Railway exposes the path to
the app, which stores `checkpoints.db` there. Without a volume the server still runs but
loses every conversation on each redeploy (the log says so).

## 4. Variables
| Variable | Value |
|---|---|
| `OPENAI_API_KEY` | your key |
| `OPENAI_MODEL` | `gpt-4o` (optional) |
| `ACCESS_TOKENS` | output of `python scripts/make_tokens.py 20` (one per user, comma-separated) |
| `MODEL_PLANNER`, `MODEL_MATCHER`, `MODEL_CLARIFIER` | optional; default `gpt-6-sol` |
| `CLARIFY_THRESHOLD` | optional; default `90` (how sure Dalila must be before building) |

The server **refuses to start on Railway without `ACCESS_TOKENS`**, so a public URL can
never be open by accident.

## 5. Public URL
Settings → Networking → Generate Domain. You get `https://<name>.up.railway.app`.
Check `https://<name>.up.railway.app/api/health` returns `{"status":"ok",...}`.

## 6. Package the extension
```
python scripts/package_extension.py https://<name>.up.railway.app
```
Writes `dist/dalila-extension.zip` with the server URL baked in, ready to upload to the
Store (step 7).

The release build asks only for your server and `*.abafusion.ai`; the localhost
and `*.up.railway.app` entries in `extension/manifest.json` are dev-only and are
stripped. Bump `version` in the manifest before every Store upload.

## 7. Publish on the Chrome Web Store
1. Register at the Chrome Web Store Developer Dashboard (one-time fee, 2-step
   verification on the Google account).
2. New item → upload `dist/dalila-extension.zip`.
3. Listing: description, a 128x128 icon, at least one 1280x800 screenshot.
4. Privacy tab: single purpose ("design ABA Fusion flows from chat and insert
   them into the canvas"); justify `storage` (settings, token, conversation id)
   and each host (the platform page for the widget and flow creation, your
   server for the assistant); declare that chat text and uploaded files are sent
   to your server and to OpenAI; no remote code; a privacy policy URL.
5. Visibility: **Unlisted** (only people with the link can install). The server
   still rejects anyone without a token.
6. Submit for review; it can take several days. Later updates re-run step 6 of
   this guide with a higher version and auto-update on users' machines.

## 8. What each user does
1. Install from the Store link.
2. Extension options → paste the access token → Save.
3. Open the ABA Fusion canvas and use the widget.

## Operations
- **Add / revoke a user**: edit `ACCESS_TOKENS`, redeploy.
- **Spending**: set a monthly limit in the OpenAI dashboard.
- **Update the extension**: re-run step 6 and send the new zip; users click Reload on the
  extension, then refresh the tab.
- **Logs**: Railway → Deployments → View logs.
