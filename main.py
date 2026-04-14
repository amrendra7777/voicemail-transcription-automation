"""
main.py - Voicemail-to-Email Transcription Pipeline Orchestrator

Entry point for Phase 2. Runs a polling loop that:
1. Authenticates with Microsoft Graph via OAuth2 client credentials
2. Fetches unread emails with attachments
3. Filters for audio/* MIME type attachments
4. Uploads audio to Azure Blob Storage (GDPR audit retention)
5. Transcribes and summarizes audio via Groq API
6. Replies to the sender with the transcription report
7. Marks the email as read (ONLY after reply succeeds)

Supports DRY_RUN mode for safe testing against live mailboxes.

Error handling:
    - 401: Force token refresh, retry once
    - 429: Exponential backoff with jitter (60s start, 600s cap)
    - 404 on attachment: Log and skip, continue processing
    - Groq failure: Send failure-notification reply, mark as read
    - Reply send failure: Do NOT mark as read (retry on next poll)
"""

import os
import sys
import time
import random
import logging

from dotenv import load_dotenv
import requests

from auth import GraphAuthManager
from graph_client import GraphMailClient
from storage import BlobStorageManager
from processor import TranscriptionManager
from database import ProcessedMessageDB

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

POLLING_INTERVAL = int(os.getenv("POLLING_INTERVAL_SECONDS", "60"))
DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"
TEST_MODE = os.getenv("TEST_MODE", "false").lower() == "true"

# Backoff configuration for 429 rate limiting
BACKOFF_BASE = 60     # seconds
BACKOFF_CAP = 600     # seconds
backoff_delay = BACKOFF_BASE


def reset_backoff() -> None:
    """Resets the exponential backoff delay to the base value."""
    global backoff_delay
    backoff_delay = BACKOFF_BASE


def apply_backoff(retry_after: int = None) -> None:
    """
    Applies exponential backoff with jitter.

    Args:
        retry_after: Value from the Retry-After header, if present.
    """
    global backoff_delay

    if retry_after:
        delay = retry_after
        logger.info("Using Retry-After header value: %ds.", delay)
    else:
        jitter = random.uniform(0, backoff_delay * 0.1)
        delay = min(backoff_delay + jitter, BACKOFF_CAP)
        backoff_delay = min(backoff_delay * 2, BACKOFF_CAP)
        logger.info("Backoff delay: %.1fs (next: %.1fs, cap: %ds).", delay, backoff_delay, BACKOFF_CAP)

    time.sleep(delay)


def process_single_email(
    message: dict,
    graph_client: GraphMailClient,
    storage: BlobStorageManager,
    processor: TranscriptionManager,
    db: ProcessedMessageDB,
) -> None:
    """
    Processes a single email through the full pipeline.

    Pipeline order: fetch -> download -> filter -> store -> transcribe -> reply -> mark_as_read
    mark_as_read is ALWAYS the final step and ONLY called after reply succeeds.

    Args:
        message: A message dict from the Graph API.
        graph_client: Authenticated Graph mail client.
        storage: Azure Blob Storage manager.
        processor: Groq transcription/summarization processor.
        db: SQLite database for idempotency tracking.
    """
    message_id = message["id"]
    subject = message.get("subject", "(no subject)")
    sender = message.get("from", {}).get("emailAddress", {}).get("address", "unknown")

    # Step 1: Check idempotency
    if db.is_processed(message_id):
        logger.info("Skipping already-processed message: %s", subject)
        return

    logger.info("Processing email from '%s': '%s'", sender, subject)

    # Step 2: Filter audio attachments by MIME type
    raw_attachments = message.get("attachments", [])
    audio_attachments = graph_client.filter_audio_attachments(raw_attachments)

    if not audio_attachments:
        logger.info("No valid audio attachments in email '%s'. Sending notification.", subject)
        if DRY_RUN:
            logger.info("[DRY RUN] Would have sent no-audio reply to %s", sender)
        else:
            graph_client.send_no_audio_reply(message_id)
            graph_client.mark_as_read(message_id)
        db.mark_processed(message_id)
        return

    # Step 3: Process each valid audio attachment
    all_reports = []
    had_failure = False

    for attachment in audio_attachments:
        att_name = attachment.get("name", "unknown")

        # Download attachment bytes
        try:
            audio_bytes = graph_client.download_attachment_bytes(attachment)
        except (KeyError, Exception) as e:
            logger.error("Failed to download attachment '%s': %s", att_name, e)
            continue

        # Upload to Azure Blob Storage (GDPR audit retention only)
        try:
            storage.upload_audio(audio_bytes, att_name, message_id)
        except Exception as e:
            # Storage upload failure is non-fatal; log and continue processing
            logger.error("Blob upload failed for '%s': %s (continuing)", att_name, e)

        # Transcribe and summarize (reads from in-memory bytes, NOT from blob)
        try:
            result = processor.process_audio_bytes(audio_bytes, att_name)
            all_reports.append(result["report"])
        except Exception as e:
            logger.error("Transcription/summarization failed for '%s': %s", att_name, e)
            had_failure = True
            # Send failure notification reply to sender
            try:
                if DRY_RUN:
                    logger.info("[DRY RUN] Would have sent failure reply to %s for '%s'", sender, att_name)
                else:
                    graph_client.send_failure_reply(message_id, att_name, str(e))
            except Exception as reply_err:
                logger.error("Failed to send failure reply: %s", reply_err)
                # Reply failed: do NOT mark as read, leave for next poll cycle
                return

    # Step 4: Send consolidated reply with all reports
    if all_reports:
        combined_report = "\n\n---\n\n".join(all_reports)
        try:
            if DRY_RUN:
                logger.info("[DRY RUN] Would have sent reply to %s", sender)
                logger.info("[DRY RUN] Report preview:\n%s", combined_report[:500])
            else:
                graph_client.send_reply(message_id, combined_report)
        except Exception as e:
            logger.error("Reply send failed for message '%s': %s", subject, e)
            # Reply failed: do NOT mark as read, leave for next poll cycle
            return

    # Step 5: Mark as read (FINAL STEP, only after reply succeeds)
    if not DRY_RUN:
        try:
            graph_client.mark_as_read(message_id)
        except Exception as e:
            logger.error("Failed to mark message as read: %s", e)

    db.mark_processed(message_id)
    logger.info("Completed processing for email: '%s'", subject)


def run_poll_cycle(
    auth_manager: GraphAuthManager,
    graph_client: GraphMailClient,
    storage: BlobStorageManager,
    processor: TranscriptionManager,
    db: ProcessedMessageDB,
) -> None:
    """
    Executes a single poll cycle: fetch and process all unread emails.

    Handles HTTP error codes with structured responses:
        - 401: Force token refresh and retry once
        - 429: Exponential backoff with jitter

    Args:
        auth_manager: OAuth2 token manager.
        graph_client: Graph mail client.
        storage: Azure Blob Storage manager.
        processor: Groq processor.
        db: SQLite idempotency database.
    """
    try:
        messages = graph_client.fetch_unread_emails()
        reset_backoff()
    except requests.HTTPError as e:
        status_code = e.response.status_code if e.response is not None else None

        if status_code == 401:
            logger.warning("Received 401. Forcing token refresh and retrying.")
            try:
                new_token = auth_manager.get_access_token(force_refresh=True)
                graph_client.update_token(new_token)
                messages = graph_client.fetch_unread_emails()
                reset_backoff()
            except Exception as retry_err:
                logger.error("Retry after token refresh failed: %s", retry_err)
                return

        elif status_code == 429:
            retry_after_header = e.response.headers.get("Retry-After")
            retry_after = int(retry_after_header) if retry_after_header else None
            logger.warning("Rate limited (429). Applying backoff.")
            apply_backoff(retry_after)
            return

        else:
            logger.error("HTTP error fetching emails: %s", e)
            return
    except Exception as e:
        logger.error("Unexpected error fetching emails: %s", e)
        return

    if not messages:
        logger.info("No unread emails with attachments.")
        return

    for message in messages:
        try:
            process_single_email(message, graph_client, storage, processor, db)
        except Exception as e:
            msg_id = message.get("id", "unknown")
            logger.error("Unhandled error processing message %s: %s", msg_id[:16], e)


def main() -> None:
    """Entry point: initializes all components and starts the polling loop."""
    logger.info("=" * 60)
    logger.info("Voicemail-to-Email Transcription Pipeline - Phase 2")
    logger.info("=" * 60)

    if TEST_MODE:
        logger.info(
            "[TEST MODE] Using device code flow. "
            "Open the URL below in your browser to authenticate."
        )

    if DRY_RUN:
        logger.info("[DRY RUN] Mode enabled. Replies and read-marks will be skipped.")

    try:
        auth_manager = GraphAuthManager()
        token = auth_manager.get_access_token()
        graph_client = GraphMailClient(access_token=token, test_mode=TEST_MODE)
        storage = BlobStorageManager()
        processor = TranscriptionManager()
        db = ProcessedMessageDB()
    except Exception as e:
        logger.error("Failed to initialize pipeline components: %s", e)
        sys.exit(1)

    logger.info("Pipeline initialized. Polling every %ds.", POLLING_INTERVAL)

    try:
        while True:
            run_poll_cycle(auth_manager, graph_client, storage, processor, db)
            logger.info("Next poll in %ds.", POLLING_INTERVAL)
            time.sleep(POLLING_INTERVAL)
    except KeyboardInterrupt:
        logger.info("Shutdown signal received. Exiting gracefully.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
