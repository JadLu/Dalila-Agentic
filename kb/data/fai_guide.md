# FAI Guide — Fusion AI (F-Automation) Node Reference — Complete Documentation
Extracted from https://fusion-ai-guides.lovable.app/ (Fusion AI Academy, ABA Technology).

## Platform overview
Fusion AI (F-Automation) is a node-based automation platform. The full palette contains ~1,500 draggable nodes across 13 domains and 67 sub-categories (~21,200 configurable parameters). This guide documents 35 nodes in depth, across 4 categories:

1. **Triggers & Ingress (10):** Manual Trigger, Cron, Interval, Webhook Trigger, Gmail — New Message Trigger, Google Sheets — New Rows Trigger, Google Drive — New File Trigger, MQTT Trigger, Slack Trigger, WebSocket Trigger
2. **Actions & Connectors (15):** Respond to Webhook, HTTP Request, Google Sheets — Values, Google Docs, Google Forms, GoFile Upload File, Al Bayane RSS Feed, MongoDB Query, MongoDB Action, Postgres Action, MQTT Publish, Slack Action, Discord Action, WebSocket Send, IDoc to JSON Converter
3. **AI & LLM (3):** Agent, OpenAI LLM, Google LLM
4. **Orchestration & Transformation (7):** Filter, Switch, Merge, Function, Throttle Time, Parse Base64, If-Else

Every node guide follows the same 8-part structure: 1·Role, 2·When to use, 3·Workflow (BPMN diagram), 4·Configuration, 5·Expected result, 6·Video demo, 7·Watch out (pitfalls), 8·Use cases.

Domain distribution of the full 1,500-node palette: Storage & Files 17.9%, Databases & Memory 12.2%, Communication & Messaging 11.5%, Web Search & Information 10.9%, Triggers & Ingress 9.3%, Business & Commerce 9.3%, Security & Networking 8.9%, Generative AI & LLMs 6.5%, Healthcare & Life Sciences 4.9%, DevOps & Cloud Management 3.9%, Data Transformation (ETL) 2.6%, Orchestration 1.5%, Utilities & Misc 0.5%.

# FAI Guide — Fusion AI (F-Automation) Node Reference
## Category 1: Triggers & Ingress (10 nodes)

Source: https://fusion-ai-guides.lovable.app/ — Fusion AI Academy, ABA Technology.
Every node guide follows the same 8-part structure: 1·Role, 2·When to use, 3·Workflow (BPMN), 4·Configuration, 5·Expected result, 6·Video demo, 7·Watch out, 8·Use cases.

**Standard mini-demo (applies to every node):** add the node → open Edit Node panel and fill minimum required parameters → connect it to a Function node with `return "hello world"` → connect Function → Log → save and fire; expected Log output: `hello world`. ("No output yet" means the trigger has not fired yet.)

---

## #01 Manual Trigger (trigger · Beginner)
**Goal:** Start a workflow on demand by clicking Run — no schedule, no external event.

**When to use:** Test a workflow while building; replay a scenario without waiting for a trigger; give a human operator a manual action button; validate an end-to-end chain before wiring Cron or Webhook.

**Typical workflows:**
- Manual Trigger → Function → Log
- Manual Trigger → HTTP Request → Google Sheets
- Manual Trigger → Agent → Google Docs

**Reference flow:** Manual Trigger (click Run) → Function (`return 'hello world'`) → Log (output)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Label | Human-readable name shown on the canvas. |
| Description | Purpose of the button, visible to teammates. |
| Parameters | None required. |

**Expected result:** Each click starts the workflow and the downstream nodes receive the trigger event.

**Watch out:**
| Check | Explanation |
|---|---|
| Production use | Prefer Cron / Webhook for real automation; keep Manual for humans and tests. |
| Permissions | Restrict who can press the button in shared workspaces. |
| Idempotence | Make sure replaying the workflow does not create duplicates. |

**Real-world use cases:** OCR pipeline dry run before wiring Drive Trigger; regression check before releasing to STG; one-off Slack broadcast triggered by an ops engineer.

---

## #02 Cron (trigger · Beginner)
**Goal:** Start a workflow automatically on a schedule using a standard 5-field cron expression.

**When to use:** Automate a repetitive task; run a workflow at a precise time of day; poll an API or database on a schedule; replace a manual run with a planned one.

**Typical workflows:**
- Cron → HTTP Request → Google Sheets
- Cron → Gmail Send
- Cron → Agent → Google Docs

**Reference flow:** Cron (`0 9 * * *`) → Function (build payload) → HTTP Request (POST /api) → Log

**Configuration:**
| Parameter | Explanation |
|---|---|
| Label | Display name of the scheduler. |
| Schedule | Cron expression `m h dom mon dow` (e.g. `*/15 * * * *`). |
| Timezone | Timezone of the schedule (default: server TZ). |

Cron examples:
```
0 9 * * *      # every day at 09:00
*/15 * * * *   # every 15 minutes
0 8 * * 1-5    # weekdays at 08:00
```

**Expected result:** At every scheduled tick the workflow runs automatically and downstream nodes execute.

**Watch out:**
| Check | Explanation |
|---|---|
| Frequency | Avoid `* * * * *` in production — start with 15 min or hourly. |
| Timezone | Confirm the timezone matches business hours. |
| Idempotence | Cron can double-run during deploys — protect writes. |

**Real-world use cases:** Daily 09:00 report generated to Google Docs; every 15 min sync from Postgres → dashboard; weekly Monday 08:00 Slack digest.

---

## #03 Interval (trigger · Beginner)
**Goal:** Emit a tick at a fixed interval in milliseconds, without a cron expression.

**When to use:** Refresh data every few seconds; poll an API on a simple rhythm; feed a realtime dashboard; heartbeat / keep-alive workflows.

**Typical workflows:**
- Interval → HTTP Request → Log
- Interval → MongoDB Query → WebSocket Send
- Interval → MQTT Publish

**Reference flow:** Interval (every 5000 ms) → HTTP Request (GET /status) → Log

**Configuration:**
| Parameter | Explanation |
|---|---|
| IntervalMs | Delay between ticks in ms (e.g. `5000` = 5 s). |
| Label / Description | Document the intent of the polling. |

**Expected result:** The workflow runs every IntervalMs milliseconds until the workflow is stopped.

**Watch out:**
| Check | Explanation |
|---|---|
| Frequency | Very short intervals saturate CPU, network and API quotas. |
| Cron vs Interval | Cron = precise time; Interval = regular rhythm. |
| Stop | Disable in dev to avoid endless runs. |

**Real-world use cases:** Realtime IoT dashboard; polling a queue every 2 s; refreshing an OAuth token loop.

---

## #04 Webhook Trigger (trigger · Intermediate)
**Goal:** Expose an HTTP endpoint that starts the workflow whenever a request arrives.

**When to use:** Receive form submissions; accept 3rd-party webhooks (Stripe, GitHub…); build a lightweight API endpoint; integrate with any system that can POST JSON.

**Typical workflows:**
- Webhook Trigger → Function → Respond to Webhook
- Webhook Trigger → Postgres Action → Respond to Webhook
- Webhook Trigger → Agent → Respond to Webhook

**Reference flow:** Webhook (POST /hook/xyz) → Function (validate body) → Postgres (insert) → Respond (200 OK)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Path | URL path of the endpoint (e.g. /hook/abc). |
| Method | GET, POST, PUT, DELETE… |
| Mode | immediate (respond after run) or deferred (respond node explicit). |
| Auth | Header/token check if you need to protect the endpoint. |

**Expected result:** Each incoming request starts the workflow with `body`, `headers`, `query` available downstream.

**Watch out:**
| Check | Explanation |
|---|---|
| Security | Public endpoint — always verify a signature/token. |
| Timeouts | Long workflows must use deferred mode with Respond to Webhook. |
| Payload size | Very large payloads may be rejected — cap upstream. |

**Real-world use cases:** Stripe payment_intent.succeeded → send receipt; GitHub push → run CI workflow; contact form → save + notify Slack.

---

## #07 Gmail — New Message Trigger (trigger · Intermediate)
**Goal:** Detect newly received Gmail messages and emit each one into the workflow. (Has a linked Auth Guide for refresh tokens / reconnecting the integration.)

**When to use:** React to a client email automatically; extract attachments (invoices, POs); route emails to Slack/Sheets by keyword; feed an AI agent with fresh email content.

**Typical workflows:**
- Gmail Trigger → Filter → Google Sheets
- Gmail Trigger → Switch → Slack Action
- Gmail Trigger → Agent → Gmail Send (reply)

**Reference flow:** Gmail Trigger (poll INBOX) → Filter (subject match) → Slack Action (post to #alerts)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Query | Gmail search string (e.g. `is:unread from:client`). |
| IntervalMs | Polling interval in milliseconds. |
| Credentials | Google OAuth (ClientId, ClientSecret, RefreshToken). |

**Expected result:** Emits one event per new email with `id`, `subject`, `from`, `snippet` and metadata.

**Watch out:**
| Check | Explanation |
|---|---|
| Full body | The trigger emits metadata — use an HTTP/Gmail Read node for full body. |
| Quota | Poll every 60 s+ to stay within Gmail quotas. |
| Duplicates | Store processed IDs to avoid replays after restarts. |

**Real-world use cases:** Auto-log every invoice email into Sheets; trigger an AI reply for support tickets; alert on emails from a VIP list.

---

## #08 Google Sheets — New Rows Trigger (trigger · Intermediate)
**Goal:** Detect newly appended rows in a Google Sheets range and emit them. (Has a linked Auth Guide for refresh tokens.)

**When to use:** React to a form submission stored in Sheets; notify on every new order/lead; sync new rows into a database; feed an AI agent from a shared backlog.

**Typical workflows:**
- Sheets Trigger → Function → Slack Action
- Sheets Trigger → HTTP Request → MongoDB Action
- Sheets Trigger → Agent → Gmail Send

**Reference flow:** Sheets Trigger (poll range) → Function (map row) → Slack Action

**Configuration:**
| Parameter | Explanation |
|---|---|
| SpreadsheetId | Spreadsheet ID from the URL. |
| Sheet / Range | Tab name and range (e.g. A:Z). |
| IntervalMs | Polling frequency. |
| Credentials | Google OAuth with Sheets scope. |

**Expected result:** Emits an event per new row containing an array of cell values.

**Watch out:**
| Check | Explanation |
|---|---|
| Range | Wide ranges slow polling — target only useful columns. |
| Initial state | Existing rows are not replayed on start. |
| Quota | Sheets API has per-minute per-user limits. |

**Real-world use cases:** New lead in Sheets → CRM insert + Slack notify; form response → generate a Google Doc; inventory update → publish MQTT event.

---

## #10 Google Drive — New File Trigger (trigger · Intermediate)
**Goal:** Poll a Google Drive folder and emit each newly added file. (Has a linked Auth Guide for refresh tokens.)

**When to use:** Auto-process invoices dropped into a folder; OCR each new scanned document; archive / rename incoming files; feed a database from uploaded files.

**Typical workflows:**
- Drive Trigger → OCR API → Google Sheets
- Drive Trigger → HTTP Request → MongoDB Action
- Drive Trigger → Agent → Google Docs

**Reference flow:** Drive Trigger (watch folder) → HTTP Request (OCR API) → Sheets Values (append)

**Configuration:**
| Parameter | Explanation |
|---|---|
| FolderId | Drive folder to watch. |
| IntervalMs | Polling interval. |
| MimeType | Optional filter (application/pdf, image/*…). |
| Credentials | Google OAuth with Drive scope. |

**Expected result:** Emits `{id, name, mimeType, webViewLink}` per newly added file.

**Watch out:**
| Check | Explanation |
|---|---|
| Polling | Very short intervals hit Drive quotas fast. |
| Duplicates | Track processed IDs to avoid reprocessing. |
| Permissions | The OAuth account must see the folder. |

**Real-world use cases:** Accounting inbox → OCR → Sheets; ops uploads → auto-index into Postgres; design deliveries → notify Slack.

---

## #21 MQTT Trigger (trigger · Intermediate)
**Goal:** Trigger the workflow whenever a message arrives on subscribed MQTT topics.

**When to use:** Ingest IoT sensor data in realtime; react to an event published by another system; listen to a distributed command bus; chain IoT → database or IoT → alerts.

**Typical workflows:**
- MQTT Trigger → Function → MongoDB Action
- MQTT Trigger → Filter → Slack Action
- MQTT Trigger → Agent → Google Sheets

**Reference flow:** MQTT Trigger (sensors/#) → Filter (value > 80) → Slack Action (alert)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Broker URL | Broker address (e.g. `mqtt://broker.local:1883`). |
| Topics | Topics to subscribe, with `+` / `#` wildcards. |
| QoS | 0, 1 or 2 delivery guarantee. |
| Credentials | Username / Password if required. |

**Expected result:** Emits `{topic, payload, qos, retain}` for every message.

**Watch out:**
| Check | Explanation |
|---|---|
| Wildcards | `#` catches everything — beware volume. |
| Reconnection | Broker must be reachable — handle disconnects. |
| Payload | Payload is bytes — parse to JSON in a Function. |

**Real-world use cases:** Temperature > threshold → Slack alert; machine state change → Postgres insert; command bus → route to worker workflows.

---

## #23 Slack Trigger (trigger · Intermediate)
**Goal:** Trigger the workflow on Slack events (messages, reactions, mentions, slash commands). (Has linked Auth Guide + Slack API scopes documentation.)

**When to use:** Build a Slack bot that reacts to messages; route mentions to the right workflow; catch reactions as a lightweight approval flow.

**Typical workflows:**
- Slack Trigger → Agent → Slack Action (reply)
- Slack Trigger → Function → Postgres Action

**Reference flow:** Slack Trigger (app_mention) → Agent (answer) → Slack Action (reply in thread)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Event | message, app_mention, reaction_added… |
| Channels | Optional channel filter. |
| Credentials | Slack app token / signing secret. |

**Expected result:** Emits the Slack event payload (user, text, channel, ts…).

**Watch out:**
| Check | Explanation |
|---|---|
| Signature | Always verify the Slack signature. |
| Loops | A bot replying to itself → infinite loop; filter your bot user. |
| Scopes | Grant only what your bot really needs. |

**Real-world use cases:** Support bot in #help; reaction-based approvals; slash command → workflow.

---

## #26 WebSocket Trigger (trigger · Advanced)
**Goal:** Trigger the workflow on WebSocket messages, as client or as server.

**When to use:** Ingest a realtime market feed; expose your own WS endpoint; sync live UI events to workflows.

**Typical workflows:**
- WS Trigger (client) → Function → MongoDB Action
- WS Trigger (server) → Agent → WS Send

**Reference flow:** WS Trigger (onmessage) → Function (parse) → MongoDB Action (insert)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Mode | client (connect to URL) or server (host). |
| URL / Port | Depending on mode. |
| Reconnect | Auto-reconnect with backoff. |

**Expected result:** Emits each incoming message as an event.

**Watch out:**
| Check | Explanation |
|---|---|
| Backpressure | Fast producers can overwhelm downstream nodes. |
| Auth | Server mode requires token/handshake validation. |
| State | WS is stateful — keep connection state clean. |

**Real-world use cases:** Live chat sync; realtime dashboard feed; trading data ingestion.
# FAI Guide — Fusion AI (F-Automation) Node Reference
## Category 2: Actions & Connectors (15 nodes)

**Standard mini-demo for action nodes:** start from a Manual Trigger → connect it to the action node → fill in only required parameters (leave optional fields empty for the first test) → connect the action node → Log → Run. Verify the Log shows the expected result, then force an error case (bad credential, wrong ID…) to observe the "error" output and validate both branches before production.

---

## #05 Respond to Webhook (action · Intermediate)
**Goal:** Return a custom HTTP response (status, headers, body) to the caller of a Webhook Trigger.

**When to use:** Reply to a webhook with a computed JSON payload; return a specific status code (200, 400, 404…); send back a file or redirect; split webhook validation vs actual work.

**Typical workflows:**
- Webhook Trigger → Function → Respond to Webhook
- Webhook Trigger → Agent → Respond to Webhook

**Reference flow:** Webhook → Function (build reply) → Respond (200 JSON)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Status | HTTP status code returned to the caller. |
| Headers | Response headers (Content-Type, CORS…). |
| Body | String or object serialized as JSON. |

**Expected result:** The webhook caller receives exactly the response you defined.

**Watch out:**
| Check | Explanation |
|---|---|
| Only once | Only one Respond node fires per request. |
| Deferred mode | Requires the Webhook Trigger to be in deferred mode. |
| Errors | Wrap the run in try/catch to always respond, even on failure. |

**Real-world use cases:** Return the created record after insert; return a signed URL for upload; reply with a 202 while background work runs.

---

## #06 HTTP Request (action · Intermediate)
**Goal:** Perform any HTTP call — REST API, webhook, download — from inside a workflow.

**When to use:** Call an external REST API; send data to a 3rd-party system; bridge two services Fusion AI does not natively support; trigger an OCR / AI service by HTTP.

**Typical workflows:**
- Manual Trigger → HTTP Request → Log
- Cron → HTTP Request → Google Sheets
- Webhook → HTTP Request (upstream API) → Respond

**Reference flow:** Manual → HTTP Request (GET /users/1) → Log

**Configuration:**
| Parameter | Explanation |
|---|---|
| Method | GET, POST, PUT, PATCH, DELETE. |
| URL | Endpoint URL (supports dynamic templating). |
| Headers | Auth, Content-Type, custom headers. |
| Body | JSON, form-urlencoded, raw text. |
| Timeout / Retry | Protect against slow endpoints. |

**Expected result:** Returns `{status, headers, body}` on the success output, or the error on error output.

**Watch out:**
| Check | Explanation |
|---|---|
| Secrets | Never hardcode API keys — use the secrets vault. |
| Errors | Non-2xx responses go through the error path — always handle it. |
| Rate limits | Add Throttle Time or retry-backoff for chatty APIs. |

**Real-world use cases:** OCR call to Google Vision / Textract; push a record into a CRM; download a file and forward it to Drive.

---

## #09 Google Sheets — Values (action · Intermediate)
**Goal:** Read, append or update values in a Google Sheet — the workhorse for tabular data. (Has a linked Auth Guide for refresh tokens.)

**When to use:** Append a computed row; update a status cell; read a lookup table; prepare data for a downstream report.

**Typical workflows:**
- Webhook → Function → Google Sheets Values (append)
- Cron → HTTP Request → Google Sheets Values (append)
- Gmail Trigger → Google Sheets Values (append)

**Reference flow:** Trigger → Function (shape row) → Sheets Values (append A:Z)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Operation | append / update / get. |
| SpreadsheetId | Target spreadsheet. |
| Range | A1 notation (e.g. Sheet1!A:D). |
| Values | 2D array of values. |

**Expected result:** Returns `updatedRange`, `updatedRows`, `updatedCells` on success.

**Watch out:**
| Check | Explanation |
|---|---|
| Row shape | Column order must match your sheet. |
| Rate limits | Batch writes when possible. |
| Locale | Numbers/dates depend on the sheet locale. |

**Real-world use cases:** Central logbook for every workflow run; materialized report updated hourly; cheap CRM built on top of a spreadsheet.

---

## #11 Google Docs (action · Intermediate)
**Goal:** Create, read or update Google Docs — perfect for auto-generated reports. (Has a linked Auth Guide.)

**When to use:** Generate a daily/weekly report; turn an AI answer into a shareable doc; append meeting notes to a running doc; fill a templated document.

**Typical workflows:**
- Agent → Google Docs (createDocument)
- Cron → HTTP Request → Google Docs (append)
- Gmail Trigger → Function → Google Docs

**Reference flow:** Trigger → Agent (summarize) → Google Docs (createDocument)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Operation | createDocument / get / update / batchUpdate. |
| DocumentId | Target doc (for get/update). |
| Content / Requests | Text to insert or structured requests. |
| Credentials | Google OAuth. |

**Expected result:** Returns the created/updated document ID and URL.

**Watch out:**
| Check | Explanation |
|---|---|
| Permissions | The OAuth account must have edit access. |
| Format | batchUpdate uses a strict schema — validate. |
| Quota | API limits apply per minute. |

**Real-world use cases:** AI-generated daily brief; auto-fill a customer report; append transcripts from calls.

---

## #12 Google Forms (action · Intermediate)
**Goal:** Read Google Forms responses and manage form metadata. (Has a linked Auth Guide.)

**When to use:** Sync responses to a database or CRM; react to a new submission with a workflow; snapshot survey answers for reporting; combine forms with an AI summariser.

**Typical workflows:**
- Cron → Google Forms (getResponses) → Sheets
- Cron → Google Forms → Agent (summary) → Slack

**Reference flow:** Cron → Google Forms (getResponses) → Sheets Values (append)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Operation | getForm / getResponses / listResponses. |
| FormId | Google Form identifier. |
| Credentials | Google OAuth with Forms scope. |

**Expected result:** Returns the form schema or the array of responses with answers.

**Watch out:**
| Check | Explanation |
|---|---|
| Polling | Forms API is not push — you must poll. |
| Pagination | Handle nextPageToken for large forms. |
| Schema drift | Question IDs change if you edit the form. |

**Real-world use cases:** Weekly NPS survey → summary Slack post; registration form → CRM insert; event feedback → auto-report.

---

## #13 GoFile Upload File (action · Beginner)
**Goal:** Upload a file to GoFile.io from a URL and get back a shareable link.

**When to use:** Share a large file publicly; offload heavy attachments outside email; provide a download link from a workflow.

**Typical workflows:**
- Drive Trigger → GoFile Upload → Slack Action (share link)
- HTTP Request (fetch) → GoFile Upload → Gmail Send

**Configuration:**
| Parameter | Explanation |
|---|---|
| FileUrl | URL of the file to upload. |
| Token | Optional GoFile account token. |

**Expected result:** Returns `downloadPage` URL and file metadata.

**Watch out:**
| Check | Explanation |
|---|---|
| Public link | Files are publicly accessible — avoid sensitive data. |
| Size | Very large files may time out — pre-check. |

**Real-world use cases:** Share auto-generated reports; publish an OCR output as a downloadable file.

---

## #14 Al Bayane RSS Feed (action · Beginner)
**Goal:** Fetch the latest news items from the Al Bayane Moroccan RSS feed.

**When to use:** Curate news for an internal digest; feed an AI summariser with fresh articles; trigger notifications on breaking topics.

**Typical workflows:**
- Cron → Al Bayane RSS → Filter → Slack Action
- Cron → Al Bayane RSS → Agent → Google Docs

**Configuration:**
| Parameter | Explanation |
|---|---|
| Limit | Maximum number of items to fetch. |

**Expected result:** Returns an array of `{title, link, pubDate, description}`.

**Watch out:**
| Check | Explanation |
|---|---|
| Frequency | Poll every 15–30 min — RSS is not realtime. |
| Duplicates | Deduplicate on `link`. |

**Real-world use cases:** Morning press review Slack post; trend detection on specific keywords.

---

## #18 MongoDB Query (action · Intermediate)
**Goal:** Run a find / aggregate query against MongoDB or Cosmos Mongo API.

**When to use:** Read documents matching a filter; run an aggregation pipeline for analytics; feed a report or dashboard from Mongo.

**Typical workflows:**
- Cron → MongoDB Query → Function → Slack Action
- Webhook → MongoDB Query → Respond

**Configuration:**
| Parameter | Explanation |
|---|---|
| Connection | Mongo connection string / vault reference. |
| Database / Collection | Target namespace. |
| Operation | find or aggregate. |
| Query / Pipeline | MongoDB filter object or pipeline array. |

**Expected result:** Returns the array of matching documents.

**Watch out:**
| Check | Explanation |
|---|---|
| Index | Filter on indexed fields, avoid COLLSCAN. |
| Projection | Return only the fields you need. |
| Timeouts | Cap long pipelines with $limit / $match early. |

**Real-world use cases:** Analytics rollup every hour; ad-hoc read for a webhook response; feed an AI agent with historical data.

---

## #19 MongoDB Action (action · Intermediate)
**Goal:** Execute a write operation on MongoDB: insert, update, delete or aggregate.

**When to use:** Persist incoming data; update the status of a record; bulk delete stale documents.

**Typical workflows:**
- Webhook → MongoDB Action (insertOne) → Respond
- Gmail Trigger → MongoDB Action (upsert)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Connection | Mongo connection string. |
| Database / Collection | Target namespace. |
| Operation | insertOne, updateOne, deleteMany, aggregate… |
| Document / Filter / Update | Payloads for the chosen operation. |

**Expected result:** Returns `insertedId`, `modifiedCount`, `deletedCount` depending on operation.

**Watch out:**
| Check | Explanation |
|---|---|
| Idempotence | Use upserts to safely retry. |
| Schema | Mongo is schemaless — document your shapes. |
| Batching | Prefer bulkWrite for volumes. |

**Real-world use cases:** Persist webhook events; materialise a projection from an event stream; store agent conversation memory.

---

## #20 Postgres Action (action · Intermediate)
**Goal:** Execute a SQL operation on PostgreSQL: select, insert, update or delete.

**When to use:** Read a table for a workflow; insert an incoming record; update the status after a step; delete/clean rows on schedule.

**Typical workflows:**
- Webhook → Postgres Action (INSERT) → Respond
- Cron → Postgres Action (SELECT) → Sheets Values

**Configuration:**
| Parameter | Explanation |
|---|---|
| Connection | Postgres connection string / vault reference. |
| Operation | select / insert / update / delete / raw. |
| Query | Parameterised SQL statement. |
| Params | Values bound to `$1, $2…` placeholders. |

SQL example:
```sql
SELECT id, email, status
FROM users
WHERE status = $1
ORDER BY created_at DESC
LIMIT 50;
```

**Expected result:** Returns rows / rowCount depending on the operation.

**Watch out:**
| Check | Explanation |
|---|---|
| SQL injection | Always use parameters, never string-concatenate. |
| Transactions | Wrap multi-step writes in a transaction. |
| Pool | Reuse a connection pool for throughput. |

**Real-world use cases:** Order intake → INSERT + notify; reporting → daily SELECT to Sheets; data cleanup cron.

---

## #22 MQTT Publish (action · Intermediate)
**Goal:** Publish a message to an MQTT topic from a workflow.

**When to use:** Send a command to an IoT device; broadcast a business event to other services; publish an aggregated state or metric; bridge two workflows via a broker.

**Typical workflows:**
- Cron → Function → MQTT Publish
- Webhook Trigger → MQTT Publish
- Agent → MQTT Publish (command)

**Reference flow:** Trigger → Function (build payload) → MQTT Publish (commands/device/1)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Broker URL | Target broker address. |
| Topic | Exact topic to publish on (no wildcard). |
| Payload | String, usually JSON.stringify(...). |
| QoS / Retain | Delivery guarantee + keep last message. |

**Expected result:** Returns success once the message is accepted by the broker.

**Watch out:**
| Check | Explanation |
|---|---|
| Payload | Always JSON.stringify structured data. |
| Retain | `retain=true` keeps the value — great for state, dangerous for events. |
| TLS | Prefer `mqtts://` and store credentials in the vault. |

**Real-world use cases:** Open a valve on schedule; emit a heartbeat every N seconds; push AI decisions back to the shop floor.

---

## #24 Slack Action (action · Intermediate)
**Goal:** Perform a Slack action: post a message, upload a file, manage a channel. (Has linked Auth Guide + Slack API scopes documentation.)

**When to use:** Notify a team of a business event; send a technical alert on failure; publish a daily report; reply in a thread from an AI agent.

**Typical workflows:**
- Cron → HTTP Request → Slack Action
- Gmail Trigger → Switch → Slack Action
- Agent → Slack Action (reply)

**Reference flow:** Trigger → Function (compose text) → Slack Action (postMessage #alerts)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Operation | postMessage / uploadFile / createChannel… |
| Channel | ID or name (e.g. #alerts). |
| Text / Blocks | Message content, plain text or Block Kit. |
| Credentials | Slack Bot Token (xoxb-…). |

**Expected result:** Returns Slack API response with message `ts` and channel info.

**Watch out:**
| Check | Explanation |
|---|---|
| Scopes | The bot needs chat:write, files:write, etc. |
| Rate limits | Respect Slack tiers to avoid 429. |
| Mentions | Use `<@U123>` for user mentions. |

**Real-world use cases:** Ops alerts; daily digest post; ticket status updates.

---

## #25 Discord Action (action · Intermediate)
**Goal:** Send messages and perform moderation actions on Discord.

**When to use:** Notify a community server; send DM confirmations; automate moderation tasks.

**Typical workflows:**
- Cron → Discord Action (announce)
- Webhook → Discord Action (event notif)

**Reference flow:** Trigger → Function (compose) → Discord Action (sendMessage)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Operation | sendMessage / kick / ban / addRole… |
| ChannelId / UserId | Target of the action. |
| Content | Message text (Markdown supported). |
| Bot Token | Discord bot token. |

**Expected result:** Returns Discord API response.

**Watch out:**
| Check | Explanation |
|---|---|
| Permissions | Bot needs the right roles in the server. |
| Rate limits | Discord enforces per-route limits. |

**Real-world use cases:** Release notes announcement; support ticket sync; automated welcome DM.

---

## #27 WebSocket Send (action · Advanced)
**Goal:** Send text/binary messages to a WebSocket server.

**When to use:** Push a notification to a connected UI; reply on an existing WS Trigger session; broadcast events to subscribers.

**Typical workflows:**
- WS Trigger → Function → WS Send (broadcast)
- Cron → WS Send (heartbeat)

**Configuration:**
| Parameter | Explanation |
|---|---|
| URL / Connection | WS endpoint or reused connection. |
| Payload | Text or binary message. |
| WaitResponse | Optional: wait for a response frame. |

**Expected result:** Returns success once the message is sent (or the response if waited).

**Watch out:**
| Check | Explanation |
|---|---|
| Connection reuse | Prefer reusing the trigger's socket. |
| Binary vs text | Match server expectations. |

**Real-world use cases:** Push toast to a browser client; realtime job progress update.

---

## #33 IDoc to JSON Converter (action · Advanced)
**Goal:** Convert SAP IDoc XML payloads to structured JSON (DESADV, SHPMNT, ZFREINV…).

**When to use:** Integrate SAP outputs into modern workflows; feed a data lake from IDocs; bridge SAP EDI with a REST API.

**Typical workflows:**
- Webhook (SAP push) → IDoc to JSON → MongoDB Action
- Drive Trigger (IDoc file) → IDoc to JSON → HTTP Request

**Reference flow:** Webhook (SAP push) → IDoc → JSON (parse) → MongoDB (insert)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Payload | The IDoc XML string (raw). |
| Message Type | Auto-detected or forced (DESADV, SHPMNT…). |

**Expected result:** Returns a structured JSON object matching the IDoc segments.

**Watch out:**
| Check | Explanation |
|---|---|
| Encoding | IDocs may use non-UTF-8 encodings — normalise upstream. |
| Segments | Some custom Z-segments require additional mapping. |
| Volume | Large IDocs are memory-heavy — stream when possible. |

**Real-world use cases:** SAP → data warehouse pipeline; IDoc archival with searchable JSON copy.
# FAI Guide — Fusion AI (F-Automation) Node Reference
## Category 3: AI & LLM (3 nodes)

---

## #15 Agent (agent · Advanced)
**Goal:** Use an AI agent that reasons on a task and calls other Fusion AI nodes as tools.

**When to use:** Answer a customer request drawing on several sources; analyse an email and draft a reply; query databases (Postgres, MongoDB) via tools; generate structured output from a free-form prompt.

**Typical workflows:**
- Gmail Trigger → Agent (tools: Sheets, HTTP) → Gmail Send
- Manual → Agent (tools: Postgres) → Google Docs
- Webhook → Agent → Slack Action

**Reference flow:** Trigger → Agent (reason + call tools) ← LLM (OpenAI / Google) → Output (Slack / Docs)

**Configuration:**
| Parameter | Explanation |
|---|---|
| LLM Provider | Connected LLM node (OpenAI LLM, Google LLM). |
| System Prompt | Role and rules for the agent. |
| Tools | Nodes exposed as callable tools. |
| Max Iterations | Cap on reasoning loops. |
| Thread ID | Reuse conversation memory across runs. |

**Expected result:** Returns the final assistant answer, optionally with the trace of tool calls.

**Watch out:**
| Check | Explanation |
|---|---|
| Cost | Each iteration is a paid LLM call — cap Max Iterations. |
| Security | Tools grant real capabilities — limit their scope. |
| Prompting | A crisp system prompt drastically reduces errors. |
| Auditing | Always log tool calls for review. |

**Real-world use cases:** Support triage assistant; data question → SQL → readable answer; meeting notes → structured action items.

---

## #16 OpenAI LLM (agent-llm · Intermediate)
**Goal:** Provide an OpenAI-backed LLM to an Agent node (or use it directly).

**When to use:** Power an Agent with GPT-family models; run a one-shot completion / classification; generate structured JSON output.

**Typical workflows:**
- Agent ← OpenAI LLM
- Manual → OpenAI LLM → Log

**Reference flow:** Agent ← OpenAI LLM (gpt-4o-mini) → Response

**Configuration:**
| Parameter | Explanation |
|---|---|
| Model | e.g. gpt-4o-mini, gpt-4.1. |
| Temperature | 0 = deterministic, 1 = creative. |
| Max Tokens | Cap the response length. |
| API Key | OpenAI secret key (store in vault). |

**Expected result:** Returns the completion text plus token usage.

**Watch out:**
| Check | Explanation |
|---|---|
| Cost | Track token usage — larger models are much pricier. |
| Prompt injection | Sanitise inputs before feeding them to the model. |
| Latency | Larger models = higher latency. |

**Real-world use cases:** Backbone for support agent; auto-tag incoming tickets; rewrite content in a house style.

---

## #17 Google LLM (agent-llm · Intermediate)
**Goal:** Provide a Google Gemini-backed LLM to an Agent node (or use it directly). (Has a linked Auth Guide.)

**When to use:** Power an Agent with Gemini models; prefer Google-hosted models for compliance; leverage multimodal capabilities.

**Typical workflows:**
- Agent ← Google LLM
- Manual → Google LLM → Log

**Reference flow:** Agent ← Google LLM (gemini-1.5-pro) → Response

**Configuration:**
| Parameter | Explanation |
|---|---|
| Model | e.g. gemini-1.5-flash, gemini-1.5-pro. |
| Temperature | 0–1. |
| Max Tokens | Cap response size. |
| API Key | Google AI Studio / Vertex key. |

**Expected result:** Returns the completion text.

**Watch out:**
| Check | Explanation |
|---|---|
| Quota | Free tiers have strict per-minute limits. |
| Region | Some models are region-restricted. |
| Safety filters | Google may block outputs on safety rules. |

**Real-world use cases:** Multilingual chatbot; multimodal doc understanding; long-context summarisation.
# FAI Guide — Fusion AI (F-Automation) Node Reference
## Category 4: Orchestration & Transformation (7 nodes)

---

## #28 Filter (utility · Beginner)
**Goal:** Keep only items that satisfy a JavaScript condition — drop the rest.

**When to use:** Ignore noise from a chatty trigger; route only priority items downstream; enforce business rules early.

**Typical workflows:**
- Sheets Trigger → Filter → Slack Action
- MQTT Trigger → Filter → Postgres Action

**Reference flow:** Trigger → Filter (`return item.priority === 'high'`) → Slack Action

**Configuration:**
| Parameter | Explanation |
|---|---|
| Condition | JS expression — return true to keep the item. |

```javascript
// keep only priority messages
return item.priority === 'high';
```

**Expected result:** Emits only the items where the condition returned true.

**Watch out:**
| Check | Explanation |
|---|---|
| Errors | Throwing in the condition drops the item — wrap in try/catch. |
| Complexity | Prefer Switch for multi-branch logic. |

**Real-world use cases:** Keep only unread emails; drop test webhooks in production; downsample a noisy sensor topic.

---

## #29 Switch (utility · Intermediate)
**Goal:** Route data dynamically to one of several outputs based on evaluated conditions.

**When to use:** Dispatch emails by subject or sender; sort requests by category / priority; build a decision tree (support / sales / spam); split success / error after an API call.

**Typical workflows:**
- Gmail Trigger → Switch → (Slack | Sheets | Discard)
- Webhook → Switch → Postgres / HTTP Request
- Agent → Switch → Google Docs / Google Sheets

**Reference flow:** Trigger → Switch (rules) → Slack (output A) / Sheets (default)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Mode | Expression, value, or multi-rule. |
| Rules | Ordered list: condition → output. |
| Default | Fallback output if no rule matches. |

(Edit Node panel shows per-rule: Output ID, Condition, Break.)

**Expected result:** Sends the item to the first matching output (or default).

**Watch out:**
| Check | Explanation |
|---|---|
| Order | First matching rule wins — order matters. |
| Default | Always define a default so nothing is silently lost. |
| Types | Compare consistent types (string vs number). |

**Real-world use cases:** Ticket triage by keyword; region-based routing; AB test routing.

---

## #30 Merge (utility · Intermediate)
**Goal:** Combine multiple inputs into one stream (zip or combineLatest).

**When to use:** Wait for two async branches to be ready; join enrichment data from parallel calls; aggregate two triggers into one downstream flow.

**Typical workflows:**
- (HTTP A + HTTP B) → Merge → Function → Sheets
- (Sheets + Postgres) → Merge → Agent

**Reference flow:** HTTP A + HTTP B → Merge (zip) → Function

**Configuration:**
| Parameter | Explanation |
|---|---|
| Strategy | zip (pair by index) or combineLatest (fire on any). |
| Inputs | Number and order of upstream branches. |

**Expected result:** Emits combined items according to the chosen strategy.

**Watch out:**
| Check | Explanation |
|---|---|
| Timing | zip waits — a slow branch blocks everything. |
| Memory | combineLatest keeps the last value per branch. |

**Real-world use cases:** Join user + orders from two sources; combine sensor + weather for a decision.

---

## #31 Function (action · Intermediate)
**Goal:** Run custom JavaScript on the input data — the swiss-army knife node.

**When to use:** Reshape a payload; compute a derived field; validate / normalise incoming data; prepare a payload for the next node.

**Typical workflows:**
- Trigger → Function → Any node
- Webhook → Function → HTTP Request

**Configuration:**
| Parameter | Explanation |
|---|---|
| Code | JavaScript body — receives `item`, must return a value. |

```javascript
return {
  id: item.id,
  fullName: `${item.firstName} ${item.lastName}`.trim(),
  createdAt: new Date().toISOString(),
};
```

**Expected result:** Returns whatever your code returns as the node output.

**Watch out:**
| Check | Explanation |
|---|---|
| Errors | Throwing sends the item to the error output — always test. |
| Complexity | Keep it small — extract heavy logic to a real service. |
| Sync only | Avoid unbounded async calls; use HTTP Request instead. |

**Real-world use cases:** Rename keys to match a downstream API; compute totals / hashes; attach a correlation ID.

---

## #32 Throttle Time (action · Intermediate)
**Goal:** Emit one value, then ignore inputs for a given duration — protect downstream systems.

**When to use:** Avoid spamming an API; respect a rate limit; debounce a chatty sensor topic.

**Typical workflows:**
- MQTT Trigger → Throttle Time (5s) → Slack Action
- Sheets Trigger → Throttle Time (60s) → HTTP Request

**Reference flow:** Trigger → Throttle (5 000 ms) → Slack Action

**Configuration:**
| Parameter | Explanation |
|---|---|
| DurationMs | Silence window after each emission. |

**Expected result:** Emits the first item, drops any input arriving before duration elapses.

**Watch out:**
| Check | Explanation |
|---|---|
| Data loss | Throttled items are dropped — use a buffer if you need them. |
| Placement | Place close to the noisy source, not far downstream. |

**Real-world use cases:** One Slack alert per incident, not per event; rate-limit an API call to 1/min.

---

## #34 Parse Base64 (action · Intermediate)
**Goal:** Decode a Base64 payload and parse the bytes as TXT, JSON, CSV or XLSX so downstream nodes get structured data.

**When to use:** A Google Drive / HTTP download returned a Base64 body; you need to turn a raw file blob into rows or JSON; read a CSV/XLSX attached to a Gmail message; turn a Base64 text file into plain UTF-8 text for an LLM.

**Typical workflows:**
- Manual Trigger → Google Drive File → Parse Base64 → Log
- Gmail Trigger → Parse Base64 (attachment) → Agent
- HTTP Request → Parse Base64 (CSV) → Google Sheets Values

**Reference flow:** Trigger → Drive / HTTP (get file base64) → Parse Base64 (format = csv) → Downstream (rows / json / text)

**Configuration:**
| Parameter | Explanation |
|---|---|
| Data | Base64 string, typically `outputs.<previous>.success.base64`. |
| Format | txt · json · csv · xlsx — how to interpret the decoded bytes. |
| Delimiter | CSV separator (default `,`). |
| HasHeader | Use the first row as column names for CSV / XLSX. |
| Encoding | Text encoding (utf8, latin1…). |

**Expected result:** Emits the decoded content on the success output — string for txt, object/array for json, rows for csv/xlsx.

**Watch out:**
| Check | Explanation |
|---|---|
| Encoding mismatch | Wrong encoding produces mojibake — confirm the source. |
| Large files | Very large XLSX inputs are memory-heavy; prefer streaming upstream. |
| Empty data | Guard for empty `data` — the node errors on missing input. |

**Real-world use cases:** Import a Drive CSV into a Sheet; read an XLSX report and route rows to an Agent; extract plain text from a Base64 document for summarization.

---

## #35 If-Else (utility · Beginner)
**Goal:** Split a workflow into two branches — True or False — based on a JavaScript condition.

**When to use:** Route items depending on a threshold or flag; send VIP emails one way, standard emails another; skip a downstream call when data is missing; A/B branch inside a single workflow.

**Typical workflows:**
- Manual Trigger → If-Else → Log (True) / Log (False)
- Sheets Trigger → If-Else (amount > 1000) → Slack / Sheets
- HTTP Request → If-Else (status === 200) → Continue / Retry

**Reference flow:** Trigger → If-Else (`input.tick > 3`) → True → Log / False → Log

**Configuration:**
| Parameter | Explanation |
|---|---|
| Condition | A JavaScript expression evaluated per input (e.g. `input.tick > 3`). |

**Expected result:** Emits the input on the `True` output when the condition is truthy, on the `False` output otherwise.

**Watch out:**
| Check | Explanation |
|---|---|
| Undefined fields | Guard with `input?.field` to avoid runtime errors on missing keys. |
| Type coercion | `==` vs `===` matters — prefer strict equality. |
| Both outputs | Only one branch fires per input — connect both to avoid silent drops. |

**Real-world use cases:** Only notify Slack when a form field is filled; retry an HTTP call when the status is not 200; route paid vs free plans down different pipelines.
