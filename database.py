"""
database.py - SQLite State Management for Idempotent Processing

Tracks processed email message_id values so the service does not
re-process emails after a restart or across polling cycles.

NOTE: SQLite is suitable for single-instance deployments only.
Concurrent processes accessing the same database file may cause
locking issues. For multi-instance deployments, migrate to a
networked database (e.g., PostgreSQL).
"""

import os
import sqlite3
import datetime
import logging
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "processed_messages.db"


class ProcessedMessageDB:
    """Manages SQLite database for tracking processed email message IDs."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        """
        Initializes the database connection and ensures the schema exists.

        Args:
            db_path: Path to the SQLite database file. Defaults to
                     'processed_messages.db' in the working directory.
        """
        self._db_path = db_path or DEFAULT_DB_PATH
        self._conn = sqlite3.connect(self._db_path)
        self._init_db()
        logger.info("ProcessedMessageDB initialized at '%s'.", self._db_path)

    def _init_db(self) -> None:
        """Creates the processed_messages table if it does not exist."""
        cursor = self._conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS processed_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id TEXT NOT NULL UNIQUE,
                processed_at TEXT NOT NULL
            )
        """)
        self._conn.commit()

    def is_processed(self, message_id: str) -> bool:
        """
        Checks whether a message has already been processed.

        Args:
            message_id: The Microsoft Graph API message ID.

        Returns:
            True if the message has been processed previously.
        """
        cursor = self._conn.cursor()
        cursor.execute(
            "SELECT 1 FROM processed_messages WHERE message_id = ?",
            (message_id,),
        )
        return cursor.fetchone() is not None

    def mark_processed(self, message_id: str) -> None:
        """
        Records a message as processed.

        Handles duplicate inserts gracefully via IntegrityError
        (the message_id column has a UNIQUE constraint).

        Args:
            message_id: The Microsoft Graph API message ID.
        """
        try:
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT INTO processed_messages (message_id, processed_at) VALUES (?, ?)",
                (message_id, datetime.datetime.now(datetime.timezone.utc).isoformat()),
            )
            self._conn.commit()
            logger.info("Marked message as processed: %s", message_id[:16])
        except sqlite3.IntegrityError:
            logger.warning(
                "Duplicate insert attempted for message_id: %s (already processed).",
                message_id[:16],
            )

    def close(self) -> None:
        """Closes the database connection."""
        self._conn.close()
        logger.info("Database connection closed.")
