"""
processor.py - Voicemail Transcription and Summarization Processor

Handles audio transcription via Groq's Whisper model and text summarization
via Groq's Llama model. This module is the core intelligence of the pipeline,
refactored from the Phase 1 TranscriptionManager.

IMPORTANT: This processor reads audio data directly from in-memory bytes.
It does NOT read from Azure Blob Storage. Blob storage (storage.py) is used
exclusively for GDPR-compliant audit retention. The data flow is:
    Graph API attachment -> bytes in memory -> this processor
"""

import os
import datetime
import logging
from pathlib import Path
from typing import Union

from groq import Groq

logger = logging.getLogger(__name__)


class TranscriptionManager:
    """Manages audio transcription and summarization using Groq API models."""

    def __init__(self, api_key: str = None) -> None:
        """
        Initializes the Groq client.

        Args:
            api_key: Groq API key. Falls back to GROQ_API_KEY env var.

        Raises:
            ValueError: If no API key is available.
        """
        key = api_key or os.getenv("GROQ_API_KEY")
        if not key:
            raise ValueError("GROQ_API_KEY is not set. Provide it or set it in .env.")
        self.client = Groq(api_key=key)
        self.transcription_model = "whisper-large-v3-turbo"
        self.summarization_model = "llama-3.1-8b-instant"

    def transcribe_audio(
        self, audio_source: Union[str, Path, bytes], filename: str = "audio.wav"
    ) -> str:
        """
        Transcribes audio using Groq's Whisper model.

        This method accepts either a file path or raw bytes. In Phase 2,
        the primary input is in-memory bytes piped directly from the
        Graph API attachment download.

        Args:
            audio_source: A file path (str/Path) or raw audio bytes.
            filename: Original filename hint for the API (used with bytes input).

        Returns:
            The transcribed text.

        Raises:
            TypeError: If audio_source is neither a path nor bytes.
        """
        if isinstance(audio_source, (str, Path)):
            with open(audio_source, "rb") as f:
                file_data = f.read()
            filename = Path(audio_source).name
        elif isinstance(audio_source, bytes):
            file_data = audio_source
        else:
            raise TypeError("audio_source must be a file path (str/Path) or bytes.")

        file_tuple = (filename, file_data)

        response = self.client.audio.transcriptions.create(
            file=file_tuple,
            model=self.transcription_model,
        )
        logger.info("Transcription complete for '%s'.", filename)
        return response.text

    def summarize_text(self, text: str) -> str:
        """
        Summarizes transcription text into 1-2 sentences using Groq's Llama model.

        Args:
            text: The full transcript to summarize.

        Returns:
            A 1-2 sentence professional summary.
        """
        if not text or not text.strip():
            return "No transcript available to summarize."

        response = self.client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional assistant. Summarize the provided "
                        "voicemail transcript in 1-2 concise sentences. "
                        "Do not converse, just provide the summary."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Transcript:\n{text.strip()}",
                },
            ],
            model=self.summarization_model,
        )
        summary = response.choices[0].message.content
        logger.info("Summarization complete.")
        return summary.strip()

    def format_report(
        self, filename: str, transcript: str, summary: str
    ) -> str:
        """
        Builds a structured transcription report suitable for an email reply.

        Args:
            filename: Original audio attachment filename.
            transcript: Full transcribed text.
            summary: AI-generated summary.

        Returns:
            Formatted report string.
        """
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        report = (
            "Voicemail Transcription Report\n"
            "================================\n\n"
            f"File: {filename}\n"
            f"Timestamp: {timestamp}\n\n"
            f"Summary: {summary}\n\n"
            f"Full Transcript:\n{transcript}\n"
        )
        return report

    def process_audio_bytes(
        self, audio_bytes: bytes, filename: str
    ) -> dict[str, str]:
        """
        Full processing pipeline: transcribe, summarize, and format.

        Args:
            audio_bytes: Raw audio content (in-memory, not from blob).
            filename: Original filename for context.

        Returns:
            Dict with keys: 'transcript', 'summary', 'report'.

        Raises:
            Exception: Propagated from Groq API on transcription/summarization failure.
        """
        transcript = self.transcribe_audio(audio_bytes, filename=filename)
        summary = self.summarize_text(transcript)
        report = self.format_report(filename, transcript, summary)

        return {
            "transcript": transcript,
            "summary": summary,
            "report": report,
        }
