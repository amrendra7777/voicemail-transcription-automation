"""
graph_client.py - Microsoft Graph API Mail Client

Handles fetching unread emails, downloading attachments, sending replies,
and marking messages as read.

Endpoint selection:
    - Production (TEST_MODE=false): Uses /users/{MAILBOX_USER_ID}/messages
      (application-level access via client credentials flow).
    - Test (TEST_MODE=true): Uses /me/messages (delegated access via
      device code flow for personal accounts).
"""

import os
import logging
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

# Only process attachments whose MIME contentType starts with this prefix.
AUDIO_MIME_PREFIX = "audio/"
SUPPORTED_EXTENSIONS = (".mp3", ".wav", ".m4a")

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"


class GraphMailClient:
    """Wraps Microsoft Graph REST API calls for mailbox operations."""

    def __init__(
        self,
        access_token: str,
        mailbox_user_id: Optional[str] = None,
        test_mode: bool = False,
    ) -> None:
        """
        Initializes the Graph mail client.

        Args:
            access_token: A valid OAuth2 bearer token.
            mailbox_user_id: The UPN or object ID of the target mailbox
                             (production mode only). Falls back to env var.
            test_mode: If True, uses /me endpoint (delegated permissions).
                       If False, uses /users/{id} endpoint (application permissions).
        """
        self._test_mode = test_mode

        if test_mode:
            self._base = f"{GRAPH_BASE_URL}/me"
            logger.info("GraphMailClient initialized in TEST MODE (/me endpoint).")
        else:
            self._user_id = mailbox_user_id or os.getenv("MAILBOX_USER_ID")
            if not self._user_id:
                raise ValueError("MAILBOX_USER_ID must be set in .env or passed directly.")
            self._base = f"{GRAPH_BASE_URL}/users/{self._user_id}"

        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        })

    def update_token(self, access_token: str) -> None:
        """Updates the bearer token (e.g., after a forced refresh on 401)."""
        self._session.headers["Authorization"] = f"Bearer {access_token}"
        logger.info("Access token updated on GraphMailClient.")

    def fetch_unread_emails(self) -> list[dict[str, Any]]:
        """
        Fetches unread emails that have attachments from the target mailbox.

        Returns:
            A list of message dicts with expanded attachments.

        Raises:
            requests.HTTPError: Propagated to caller for structured handling.
        """
        url = (
            f"{self._base}/messages"
            "?$filter=isRead eq false and hasAttachments eq true"
            "&$expand=attachments"
            "&$select=id,subject,from,receivedDateTime,body,attachments"
            "&$top=25"
        )
        response = self._session.get(url)
        response.raise_for_status()
        data = response.json()
        messages = data.get("value", [])
        logger.info("Fetched %d unread email(s) with attachments.", len(messages))
        return messages

    def filter_audio_attachments(
        self, attachments: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """
        Filters attachments to only include those with an audio/* MIME type
        and a supported file extension.

        Args:
            attachments: Raw attachment list from Graph API.

        Returns:
            Filtered list containing only valid audio attachments.
        """
        valid = []
        for att in attachments:
            content_type = att.get("contentType", "")
            name = att.get("name", "")

            if not content_type.lower().startswith(AUDIO_MIME_PREFIX):
                logger.warning(
                    "Skipping attachment '%s': unsupported MIME type '%s'.",
                    name, content_type,
                )
                continue

            if not any(name.lower().endswith(ext) for ext in SUPPORTED_EXTENSIONS):
                logger.warning(
                    "Skipping attachment '%s': unsupported file extension.", name
                )
                continue

            valid.append(att)

        return valid

    def download_attachment_bytes(self, attachment: dict[str, Any]) -> bytes:
        """
        Extracts raw audio bytes from an inline attachment payload.

        Graph API returns file attachments with base64-encoded contentBytes
        when using $expand=attachments.

        Args:
            attachment: A single attachment dict from the Graph API response.

        Returns:
            Decoded audio bytes.

        Raises:
            KeyError: If contentBytes is missing from the attachment.
        """
        import base64

        content_b64 = attachment.get("contentBytes")
        if not content_b64:
            raise KeyError(
                f"Attachment '{attachment.get('name', 'unknown')}' has no contentBytes."
            )
        return base64.b64decode(content_b64)

    def send_reply(self, message_id: str, reply_body: str) -> None:
        """
        Sends a reply to a specific email message.

        Args:
            message_id: The Graph API message ID to reply to.
            reply_body: The HTML or plain-text body of the reply.

        Raises:
            requests.HTTPError: Propagated to caller for structured handling.
        """
        url = f"{self._base}/messages/{message_id}/reply"
        payload = {
            "message": {
                "body": {
                    "contentType": "Text",
                    "content": reply_body,
                }
            }
        }
        response = self._session.post(url, json=payload)
        response.raise_for_status()
        logger.info("Reply sent for message_id: %s", message_id)

    def send_no_audio_reply(self, message_id: str) -> None:
        """
        Sends a reply indicating no valid audio attachments were found.

        Args:
            message_id: The Graph API message ID to reply to.
        """
        body = (
            "Voicemail Transcription Service\n"
            "--------------------------------\n\n"
            "No valid audio attachments were found in your email.\n"
            "Supported formats: .mp3, .wav, .m4a\n\n"
            "Please re-send with a supported audio file attached."
        )
        self.send_reply(message_id, body)

    def send_failure_reply(self, message_id: str, filename: str, error: str) -> None:
        """
        Sends a reply notifying the sender that transcription failed.

        Args:
            message_id: The Graph API message ID to reply to.
            filename: Name of the attachment that failed.
            error: Description of the error.
        """
        body = (
            "Voicemail Transcription Service\n"
            "--------------------------------\n\n"
            f"We were unable to transcribe the attachment: {filename}\n"
            f"Reason: {error}\n\n"
            "Our team has been notified. Please try again later or contact support."
        )
        self.send_reply(message_id, body)

    def mark_as_read(self, message_id: str) -> None:
        """
        Marks a message as read after successful processing.

        This must be the FINAL step in the processing pipeline.
        Only call after send_reply() has succeeded.

        Args:
            message_id: The Graph API message ID to update.

        Raises:
            requests.HTTPError: Propagated to caller for structured handling.
        """
        url = f"{self._base}/messages/{message_id}"
        payload = {"isRead": True}
        response = self._session.patch(url, json=payload)
        response.raise_for_status()
        logger.info("Message marked as read: %s", message_id)
