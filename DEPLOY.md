# Deploying Dalida AI on Railway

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

The server **refuses to start on Railway without `ACCESS_TOKENS`**, so a public URL can
never be open by accident.

## 5. Public URL
Settings → Networking → Generate Domain. You get `https://<name>.up.railway.app`.
Check `https://<name>.up.railway.app/api/health` returns `{"status":"ok",...}`.

## 6. Package the extension
```
python scripts/package_extension.py https://<name>.up.railway.app
```
Writes `dist/dalida-ai-extension.zip` with the server URL baked in. Send it to users with
their personal token.

## 7. What each user does
1. Unzip, `chrome://extensions` → Developer mode → Load unpacked → the folder.
2. Extension options → paste the access token → Save.
3. Open the ABA Fusion canvas and use the widget.

## Operations
- **Add / revoke a user**: edit `ACCESS_TOKENS`, redeploy.
- **Spending**: set a monthly limit in the OpenAI dashboard.
- **Update the extension**: re-run step 6 and send the new zip; users click Reload on the
  extension, then refresh the tab.
- **Logs**: Railway → Deployments → View logs.
