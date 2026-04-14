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
| Error Handling            | Basic try/except                | Structured (401/429/404/Groq/reply)      |

## Prerequisites

- Python 3.10+
- An Azure subscription (free tier works)
- A Groq API key (free tier at [console.groq.com](https://console.groq.com))

## Azure App Registration Setup

1. Go to **Azure Portal** > **Entra ID** (Azure Active Directory) > **App registrations** > **New registration**.
2. Name the application (e.g., `voicemail-transcription-pipeline`).
3. Set **Supported account types** to your organization only (single tenant).
4. After creation, note the **Application (client) ID** and **Directory (tenant) ID**.
5. Go to **Certificates & secrets** > **New client secret**. Copy the **Value** (not the Secret ID).
6. Go to **API permissions** > **Add a permission** > **Microsoft Graph** > **Application permissions**:
   - `Mail.ReadWrite`
   - `Mail.Send`
7. Click **Grant admin consent** for your organization.

### Finding MAILBOX_USER_ID

The `MAILBOX_USER_ID` is the UPN (e.g., `user@yourdomain.com`) or the Object ID of the mailbox user:

1. Go to **Entra ID** > **Users** > select the target user.
2. Copy either the **User principal name** or the **Object ID**.
3. Set it in your `.env` file.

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

## Usage

### Production Mode

```bash
python main.py
```

The pipeline will start polling every 60 seconds (configurable via `POLLING_INTERVAL_SECONDS`).

### DRY_RUN Mode

For safe testing against a live mailbox without sending replies or modifying email state:

```bash
# In your .env file, set:
DRY_RUN=true
```

In DRY_RUN mode, the pipeline runs the full flow (fetch, download, transcribe) but skips `send_reply()` and `mark_as_read()`. It logs what would have happened:

```
[DRY RUN] Would have sent reply to user@example.com
```

This is recommended for initial setup and validation before going live.

### Testing Locally (Test Mode)

Test Mode allows you to run the pipeline against a **personal Microsoft account** (@outlook.com, @hotmail.com, @live.com) using interactive device code authentication. This avoids needing an Exchange Online license or admin consent.

**Azure Portal setup for Test Mode:**

1. Go to your **App Registration** in the Azure Portal.
2. Navigate to **Authentication** > **Add a platform** > **Mobile and desktop applications**.
3. Check the box for `https://login.microsoftonline.com/common/oauth2/nativeclient` as a redirect URI.
4. Under **Supported account types**, select **"Personal Microsoft accounts only"** (or **"Accounts in any organizational directory and personal Microsoft accounts"** if you want both).
5. Go to **API permissions** > **Add a permission** > **Microsoft Graph** > **Delegated permissions**:
   - `Mail.ReadWrite`
   - `Mail.Send`
6. Remove any **Application permissions** for Mail (they require Exchange Online and will not work with personal accounts).

**Running in Test Mode:**

1. Set the following in your `.env` file:
   ```
   TEST_MODE=true
   DRY_RUN=true       # Recommended for first run
   ```
2. Run the pipeline:
   ```bash
   python main.py
   ```
3. The terminal will display a URL and a device code. Open the URL in your browser and enter the code to authenticate with your personal Microsoft account.
4. Send yourself a test email with an audio attachment (.mp3, .wav, .m4a) to your personal mailbox.
5. The pipeline will pick it up on the next poll cycle.

**Note:** In Test Mode, the pipeline uses the `/me/messages` Graph endpoint (delegated permissions) instead of `/users/{MAILBOX_USER_ID}/messages` (application permissions). `MAILBOX_USER_ID`, `AZURE_CLIENT_SECRET`, and `AZURE_TENANT_ID` are not required in Test Mode.

## Important Notes

### SQLite Limitation

The SQLite database (`processed_messages.db`) is suitable for **single-instance deployments only**. Running multiple concurrent processes against the same database file may cause locking issues. For multi-instance or distributed deployments, migrate to a networked database such as PostgreSQL.

### GDPR Compliance

- Azure Blob Storage must be provisioned in an **EU region** (e.g., `francecentral`, `westeurope`).
- Audio data may contain personal information. Configure an Azure Blob **Lifecycle Management policy** to auto-delete blobs after your retention period (e.g., 90 days).
- The processor reads audio from in-memory bytes only; blob storage serves as an audit archive.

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
