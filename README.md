# Voicemail-to-Email Transcription Pipeline

A production-grade Python system that monitors a Microsoft Outlook (Office 365) inbox for voicemail audio attachments, transcribes them using Groq's Whisper model, summarizes the content, and replies to the sender with a structured transcription report. Audio files are archived in GDPR-compliant Azure Blob Storage.

## Architecture

```
                           Polling Loop (60s)
                                 |
                                 v
+--------+    OAuth2     +--------------+    REST     +-----------+
|  Entra | <-----------> |   auth.py    | ----------> |  MS Graph |
|   ID   |   (client     |              |             |   API     |
+--------+   credentials)+--------------+             +-----------+
                                                        |       ^
                                fetch_unread_emails()   |       | send_reply()
                                download_attachment()   v       | mark_as_read()
                                               +----------------+
                                               | graph_client.py|
                                               | (MIME filter)  |
                                               +-------+--------+
                                                       |
                              audio bytes (in-memory)   |
                         +-----------------------------+
                         |                             |
                         v                             v
                  +-----------+               +--------------+
                  |storage.py |               |processor.py  |
                  |Azure Blob |               |Groq Whisper  |
                  |(GDPR only)|               |+ Llama       |
                  +-----------+               +--------------+
                                                       |
                                                       v
                                               +--------------+
                                               | database.py  |
                                               | SQLite       |
                                               | (idempotency)|
                                               +--------------+
```

**Pipeline order per email**: fetch -> download -> filter -> store -> transcribe -> reply -> mark_as_read

## Phase 1 vs Phase 2

| Feature                  | Phase 1                         | Phase 2                                  |
|--------------------------|---------------------------------|------------------------------------------|
| Input                    | Local folder scan               | Microsoft Graph API (Office 365 inbox)   |
| Authentication           | None                            | OAuth2 client credentials (MSAL)         |
| Storage                  | Local filesystem                | Azure Blob Storage (EU, GDPR-compliant)  |
| Processing               | Batch over local files          | Real-time polling loop (60s interval)    |
| Output                   | `.txt` files in `outputs/`      | Email reply to sender                    |
| State Management         | None                            | SQLite (idempotent processing)           |
| Error Handling           | Basic try/except                | Structured (401/429/404/Groq/reply)      |

## Prerequisites

- Python 3.10+
- An Azure subscription (free tier works)
- A Groq API key (free tier at [console.groq.com](https://console.groq.com))

---

## Azure App Registration Setup (Production)

> **For personal Microsoft accounts or local testing, skip to [Test Mode Setup](#test-mode-setup) below.**

1. Go to **Azure Portal** > **Entra ID** > **App registrations** > **New registration**.
2. Name the application (e.g., `voicemail-transcription-pipeline`).
3. Set **Supported account types** to your organization only (single tenant).
4. After creation, note the **Application (client) ID** and **Directory (tenant) ID**.
5. Go to **Certificates & secrets** > **New client secret**. Copy the **Value** (not the Secret ID).
6. Go to **API permissions** > **Add a permission** > **Microsoft Graph** > **Application permissions**:
   - `Mail.ReadWrite`
   - `Mail.Send`
7. Click **Grant admin consent** for your organization. Both permissions must show a green checkmark in the Status column.

> **Important:** `Mail.ReadWrite` and `Mail.Send` must be set as **Application** permissions, not Delegated. Using Delegated permissions with client credentials flow will result in 403 errors.

### Finding MAILBOX_USER_ID

The `MAILBOX_USER_ID` is the UPN (e.g., `user@yourdomain.com`) or the Object ID of the mailbox user:

1. Go to **Entra ID** > **Users** > select the target user.
2. Copy either the **User principal name** or the **Object ID**.
3. Set it in your `.env` file.

> **Note:** The Graph API endpoint used is `/users/{MAILBOX_USER_ID}/messages`. This requires an Exchange Online mailbox (Microsoft 365 subscription). Personal `@outlook.com` accounts are not supported in production mode — use Test Mode for those.

---

## Test Mode Setup

Test Mode allows you to run the full pipeline against a **personal Microsoft account** (`@outlook.com`, `@hotmail.com`, `@live.com`) using interactive device code authentication. No Exchange Online license or admin consent required.

### 1. Azure App Registration changes for Test Mode

Several manifest-level changes are required. The easiest way is to edit the manifest directly.

**Go to: Azure Portal > App registrations > your app > Manifest**

Make the following changes and click **Save**:

```json
"signInAudience": "PersonalMicrosoftAccount",
"isFallbackPublicClient": true,
"api": {
    "requestedAccessTokenVersion": 2,
    ...
}
```

> **Why these changes are needed:**
> - `signInAudience: PersonalMicrosoftAccount` — allows personal `@outlook.com` accounts to authenticate. Without this, Azure rejects the login with `AADSTS9002331`.
> - `requestedAccessTokenVersion: 2` — required when changing `signInAudience` away from `AzureADMyOrg`. Azure will reject the save without this, throwing `Property api.requestedAccessTokenVersion is invalid`.
> - `isFallbackPublicClient: true` — marks the app as a mobile/desktop public client, required for device code flow. Without this you get `AADSTS70002: The provided client is not supported for this feature`.

### 2. Add a redirect URI

1. Go to **Authentication** > **Add a platform** > **Mobile and desktop applications**.
2. Check the box for:
   ```
   https://login.microsoftonline.com/common/oauth2/nativeclient
   ```
3. Click **Configure**.

### 3. Switch to Delegated permissions

1. Go to **API permissions**.
2. Remove any **Application** permissions for `Mail.ReadWrite` and `Mail.Send`.
3. Click **Add a permission** > **Microsoft Graph** > **Delegated permissions** and add:
   - `Mail.ReadWrite`
   - `Mail.Send`
4. No admin consent is needed for delegated permissions on personal accounts.

> **Note:** When switching back to production mode, reverse this — remove Delegated permissions and re-add Application permissions with admin consent granted.

### 4. Configure `.env` for Test Mode

```env
TEST_MODE=true
DRY_RUN=true    # Recommended for first run
```

`MAILBOX_USER_ID`, `AZURE_CLIENT_SECRET`, and `AZURE_TENANT_ID` are not used in Test Mode.

### 5. Run the pipeline

```bash
python main.py
```

The terminal will print a URL and a device code:

```
To sign in, use a web browser to open the page https://www.microsoft.com/link
and enter the code XXXXXXXX to authenticate.
```

Open the URL, enter the code, and sign in with your personal Microsoft account. The pipeline will continue automatically once authenticated.

> **Auth endpoint used in Test Mode:** `https://login.microsoftonline.com/consumers`
> This is the correct endpoint for personal Microsoft accounts when `signInAudience` is `PersonalMicrosoftAccount`. Using `/common` will result in `AADSTS9002331`.

### 6. Send a test email

Send yourself an email with an audio attachment (`.mp3`, `.wav`, `.m4a`) to your personal Outlook mailbox. The pipeline will pick it up on the next poll cycle (within 60 seconds).

---

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Copy the example environment file and fill in your credentials:

```bash
cp .env.example .env
```

All variables are documented with inline comments in `.env.example`.

---

## Usage

### Production Mode

```bash
python main.py
```

The pipeline polls every 60 seconds (configurable via `POLLING_INTERVAL_SECONDS`).

### DRY_RUN Mode

Runs the full pipeline (fetch, download, transcribe) but skips `send_reply()` and `mark_as_read()`. Safe for validating against a live mailbox without side effects.

```env
DRY_RUN=true
```

Logs what would have happened:
```
[DRY RUN] Would have sent reply to user@example.com
```

Always recommended for first run in any environment.

---

## Error Handling

| Error | Behaviour |
|-------|-----------|
| 401 Unauthorized | Forces token refresh, retries once |
| 429 Rate Limited | Exponential backoff (60s start, 600s cap), respects `Retry-After` header |
| 404 on attachment | Logs warning, skips attachment, continues processing email |
| Groq failure | Sends failure-notification reply to sender, marks as read to prevent infinite retry |
| Reply send failure | Does **not** mark as read — retried on next poll cycle |

---

## Important Notes

### SQLite Limitation

The SQLite database (`processed_messages.db`) is suitable for **single-instance deployments only**. Running multiple concurrent processes against the same database file may cause locking issues. For multi-instance or distributed deployments, migrate to a networked database such as PostgreSQL.

### GDPR Compliance

- Azure Blob Storage must be provisioned in an **EU region** (e.g., `francecentral`, `westeurope`).
- Audio data may contain personal information. Configure an Azure Blob **Lifecycle Management policy** to auto-delete blobs after your retention period (e.g., 90 days).
- The processor reads audio from in-memory bytes only; blob storage serves as an audit archive only.

### Azure Blob Storage Costs

The pipeline's storage usage is minimal. Voicemail files are typically 100KB–1MB each. The Azure free tier includes 5GB storage and 20,000 read/write operations per month — sufficient for development and moderate production use. To avoid surprise charges, set a budget alert in **Azure Cost Management** (recommended threshold: $1/month).

---

## Project Structure

```
.
├── auth.py              # Microsoft Graph OAuth2 authentication (MSAL)
├── graph_client.py      # Email fetching, MIME filtering, replies, read-marking
├── storage.py           # Azure Blob Storage (GDPR audit retention)
├── processor.py         # Groq Whisper transcription + Llama summarization
├── database.py          # SQLite idempotency tracking
├── main.py              # Orchestrator with polling loop and error handling
├── requirements.txt     # Python dependencies
├── .env.example         # Environment variable template
└── .gitignore           # Git exclusions
```