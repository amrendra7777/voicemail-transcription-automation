"""
storage.py - Azure Blob Storage Manager

Handles uploading audio files to Azure Blob Storage for GDPR-compliant
audit retention. The storage account MUST be provisioned in an EU region
(e.g., francecentral, westeurope) to maintain data residency compliance.

IMPORTANT: Blob storage is used for audit and GDPR retention ONLY.
The processor.py module reads audio data directly from in-memory bytes,
NOT from blob storage. Blobs serve as a durable, compliant archive.

TODO: Configure an Azure Blob Lifecycle Management policy to auto-delete
      blobs after 90 days (or your organization's retention period).
      This can be set in the Azure Portal under:
      Storage Account > Data management > Lifecycle management.
"""

import os
import logging
import datetime
from typing import Optional

from azure.storage.blob import BlobServiceClient

logger = logging.getLogger(__name__)


class BlobStorageManager:
    """Manages audio file uploads to Azure Blob Storage for GDPR audit retention."""

    def __init__(
        self,
        connection_string: Optional[str] = None,
        container_name: Optional[str] = None,
    ) -> None:
        """
        Initializes the Azure Blob Storage client.

        The storage account backing this connection string MUST reside in an
        EU region (e.g., francecentral, westeurope) to satisfy GDPR data
        residency requirements.

        Args:
            connection_string: Azure Storage connection string. Falls back to env var.
            container_name: Target container name. Falls back to env var.

        Raises:
            ValueError: If required configuration is missing.
        """
        conn_str = connection_string or os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        self._container_name = container_name or os.getenv(
            "AZURE_STORAGE_CONTAINER_NAME", "voicemail-audio"
        )

        if not conn_str:
            raise ValueError("AZURE_STORAGE_CONNECTION_STRING must be set.")

        self._blob_service = BlobServiceClient.from_connection_string(conn_str)
        self._ensure_container_exists()
        logger.info(
            "BlobStorageManager initialized for container '%s'.", self._container_name
        )

    def _ensure_container_exists(self) -> None:
        """Creates the blob container if it does not already exist."""
        try:
            container_client = self._blob_service.get_container_client(
                self._container_name
            )
            if not container_client.exists():
                container_client.create_container()
                logger.info("Created blob container '%s'.", self._container_name)
        except Exception as e:
            logger.error("Failed to ensure container exists: %s", e)
            raise

    def upload_audio(
        self,
        audio_bytes: bytes,
        filename: str,
        message_id: str,
    ) -> str:
        """
        Uploads audio bytes to Azure Blob Storage with audit metadata.

        This upload is for GDPR-compliant archival purposes only.
        The transcription processor reads audio from in-memory bytes,
        not from this blob.

        Args:
            audio_bytes: Raw audio file content.
            filename: Original attachment filename.
            message_id: Graph API message ID for traceability.

        Returns:
            The full blob name (path) of the uploaded file.
        """
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y/%m/%d/%H%M%S"
        )
        blob_name = f"{timestamp}_{message_id[:8]}_{filename}"

        blob_client = self._blob_service.get_blob_client(
            container=self._container_name,
            blob=blob_name,
        )

        # GDPR note: This audio data may contain personal information.
        # Ensure the storage account is in an EU region and that a lifecycle
        # policy is configured to auto-delete blobs after the retention period.
        metadata = {
            "source_message_id": message_id[:64],
            "original_filename": filename[:128],
            "uploaded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }

        blob_client.upload_blob(
            audio_bytes,
            overwrite=True,
            metadata=metadata,
        )
        logger.info("Uploaded blob '%s' (%d bytes).", blob_name, len(audio_bytes))
        return blob_name
