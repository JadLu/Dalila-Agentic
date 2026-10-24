# Deploying Dalila on Railway

One service, one Postgres for conversations, the marketplace (Supabase) for flows.
Sized for ~20 users.

## Where the data lives
| Data | Store | Access |
|---|---|---|
| Flows Dalila learns from | marketplace Supabase, `workflows` with `status = 'published'` | REST API, **anon key only** (RLS: published rows and public profiles) |
| Conversations (chat text, attachment text, built flows) | a Railway Postgres of its own | `CHAT_DATABASE_URL`, over Railway's private network |
| Who owns a conversation | nothing stored: an anonymous session secret in the user's extension, signed with `SESSION_PEPPER` | `X-Dalila-Session` header |

The chat database never shares an instance with the marketplace, so a leak of one does
not expose the other. Dalila never writes to the marketplace and never uses its service
role key (the server refuses a non-anon key and warns if one is in its environment).

## 1. Push the code
Commit and push this repo to GitHub. `.env`, `data/` and `dist/` are git-ignored, so no
secret leaves your machine.

## 2. Create the service
1. Railway → New Project → Deploy from GitHub repo → pick this repo.
2. `railway.json` already sets the start command and the `/api/health` check. Python is
   pinned to 3.12 by `.python-version`.
3. Keep **one replica**: the rate limits and the flow cache are per process. Conversations
   are in Postgres, so a second replica would not lose them, but it would double the limits.

## 3. Add the chat database
In the same project: New → Database → PostgreSQL. In the Dalila service's variables set
`CHAT_DATABASE_URL` to a reference to that database's **private** URL
(`${{Postgres.DATABASE_URL}}`, host `*.railway.internal`). Do not use its public proxy URL;
if you ever must, append `?sslmode=require` (the server refuses it otherwise). The tables
are created on first start. Turn on the database's backups.

No volume is needed any more.

## 4. Variables
| Variable | Value |
|---|---|
| `OPENAI_API_KEY` | your key |
| `OPENAI_MODEL` | `gpt-4o` (optional) |
| `ACCESS_TOKENS` | output of `python scripts/make_tokens.py 20` (comma-separated). The service gate |
| `SESSION_PEPPER` | `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Rotating it ends every session |
| `CHAT_DATABASE_URL` | reference to the Railway Postgres private URL (step 3) |
| `SUPABASE_URL` | the marketplace project URL (`https://<ref>.supabase.co`) |
| `SUPABASE_ANON_KEY` | the marketplace **anon / publishable** key. Never the service role key |
| `TRUSTED_OWNER_IDS` | profile ids whose published flows may supply component code (e.g. `270c41c6-…,a4ba6aef-…`), besides verified creators and admins |
| `CHAT_RETENTION_DAYS` | optional; default `30` (idle conversations are deleted) |
| `CHAT_PER_MINUTE`, `CHAT_PER_DAY`, `IP_PER_MINUTE`, `SESSIONS_PER_HOUR` | optional abuse limits |
| `FLOW_REFRESH_SECONDS` | optional; default `60` |
| `MODEL_PLANNER`, `MODEL_MATCHER`, `MODEL_CLARIFIER` | optional; default `gpt-6-sol` |
| `CLARIFY_THRESHOLD` | optional; default `90` (how sure Dalila must be before building) |

The server **refuses to start on Railway without `ACCESS_TOKENS`, `SESSION_PEPPER` and
`CHAT_DATABASE_URL`**, or when the marketplace cannot be read at all.

## 5. Public URL
Settings → Networking → Generate Domain. You get `https://<name>.up.railway.app`.
Check `https://<name>.up.railway.app/api/health` returns `{"status":"ok", "flows":"ok",
"chat_store":"postgres", ...}`.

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
3. Listing: copy the texts from `docs/chrome-web-store.md`; the 128x128 icon is
   `extension/icons/icon128.png`; add at least one 1280x800 screenshot.
4. Privacy tab: single purpose ("design ABA Fusion flows from chat and insert
   them into the canvas"); justify `storage` (settings, token, anonymous session,
   conversation id)
   and each host (the platform page for the widget and flow creation, your
   server for the assistant); declare that chat text and uploaded files are sent
   to your server and to OpenAI, kept there for at most `CHAT_RETENTION_DAYS` days
   and erased when the user starts a new conversation; no remote code; a privacy
   policy URL: `https://<name>.up.railway.app/privacy` (served by the app; set
   `PRIVACY_CONTACT` so it shows a contact address).
5. Visibility: **Unlisted** (only people with the link can install). The server
   still rejects anyone without a token.
6. Submit for review; it can take several days. Later updates re-run step 6 of
   this guide with a higher version and auto-update on users' machines.

## 8. What each user does
1. Install from the Store link.
2. Extension options → paste the access token → Save.
3. Open the ABA Fusion canvas and use the widget.

## Operations
- **Add / revoke access**: edit `ACCESS_TOKENS`, redeploy.
- **Teach Dalila a flow**: publish it in the marketplace. Within `FLOW_REFRESH_SECONDS`
  its pattern card is searchable. Its components (custom Python) are used only when the
  owner's profile has `verified_creator = true`, `role = 'admin'`, or is in `TRUSTED_OWNER_IDS`, because that code
  is copied into other users' flows. Unpublishing removes it the same way.
- **Reference agents** (rebuilt verbatim when a user names one): publish them from a
  trusted profile with the tag `dalila-reference`.
- **Check what was learned**: `GET /api/flows/status` (access token) lists flows, how each
  is used and why one was skipped (not an ABA Fusion export, untrusted owner, or field
  definitions replaced by `[REDACTED]`).
- **Erase a user's data**: the user clicks "New conversation" (erases the previous one), or
  clears the extension's data. Everything else expires after `CHAT_RETENTION_DAYS`.
- **At rest**: conversations are encrypted on disk by the database host; the application
  adds no encryption of its own.
- **Spending**: set a monthly limit in the OpenAI dashboard.
- **Update the extension**: re-run step 6 and send the new zip; users click Reload on the
  extension, then refresh the tab.
- **Logs**: Railway → Deployments → View logs. Message text is never logged.

### Upgrading from the SQLite version
Conversations in the old volume's `checkpoints.db` are not migrated (their owners were
token hashes, now sessions); `library.db` (uploaded flows) is no longer read. Publish any
uploaded flow worth keeping in the marketplace, then detach the volume.
