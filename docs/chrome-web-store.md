# Chrome Web Store listing: Dalila

Copy each block into the matching field of the Developer Dashboard.

## Store listing

**Name:** Dalila

**Summary (≤ 132 characters):**
Design ABA Fusion agentic flows and automation workflows from a chat or a spec file, then insert them into your canvas.

**Description:**
Dalila is an assistant for ABA Fusion, on both of its canvases. Describe the flow you need, or attach
a specification (PDF, DOCX, Markdown, text or JSON), and Dalila designs it with the platform's own
components:
- Agentic flows: agents and their tools, prompt templates, routers, loops, retrieval over your
  documents, web search, and integrations such as Gmail, Slack, Notion or Google.
- Automation workflows: triggers and schedules, webhooks, AI agents, conditions, loops, and nodes for
  Google Sheets, databases, Slack and more.

- Asks clarifying questions until the request is clear, then builds.
- Every flow is validated before you see it: wiring, data types, required inputs.
- One click inserts the flow into the flow or workflow you have open, next to what is already there.
- Answers in your language.
- Edit a flow you just built by asking for the change.

Dalila needs an access token from your administrator. It only runs on ABA Fusion pages.

**Category:** Developer Tools (or Productivity)
**Language:** English

**Graphics:**
- Icon 128×128: `extension/icons/icon128.png`
- At least one screenshot, 1280×800 or 640×400: the widget open on the canvas with a built flow card.
- Optional small promo tile 440×280.

## Privacy practices tab

**Single purpose:**
Design ABA Fusion flows from a chat or a specification file and insert them into the ABA Fusion canvas.

**Permission justifications:**
- `storage`: keeps the extension's settings (server address), the access token, an anonymous
  session key and the current conversation id on this device.
- Host `https://*.abafusion.ai/*`: shows the Dalila widget on the ABA Fusion canvases (agentic flows
  and automation workflows) and adds the built flow to the open one, or creates one, when the user
  clicks "Insert into canvas".
- Host `https://<your-app>.up.railway.app/*`: the Dalila assistant server that answers the chat
  and builds the flows.

**Remote code:** No, I am not using remote code.

**Data usage (check these boxes):**
- Website content: the text the user types and the files they attach, sent to the Dalila server
  and to OpenAI to produce the answer.
- Authentication information: the access token the user enters (stored locally, sent only to the
  Dalila server).

Certify: not sold to third parties; not used or transferred for purposes unrelated to the single
purpose; not used to determine creditworthiness or for lending.

**Privacy policy URL:** `https://<your-app>.up.railway.app/privacy`

## Distribution

**Visibility:** Unlisted (only people with the link can install). The server still refuses anyone
without an access token.
