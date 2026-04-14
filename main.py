import os
import datetime
import logging
from pathlib import Path
from dotenv import load_dotenv
from groq import Groq

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

class TranscriptionManager:
    def __init__(self, api_key: str = None):
        """Initializes the Groq client. Uses GROQ_API_KEY from environment if not provided."""
        key = api_key or os.getenv("GROQ_API_KEY")
        if not key:
            raise ValueError("GROQ_API_KEY is not set. Please provide it or set it in .env.")
        self.client = Groq(api_key=key)
        self.transcription_model = "whisper-large-v3-turbo"
        self.summarization_model = "llama-3.1-8b-instant"

    def transcribe_audio(self, audio_source) -> str:
        """
        Transcribes audio using Groq's Whisper model.
        Accepts a file path (str/Path) or a byte stream (bytes).
        """
        if isinstance(audio_source, (str, Path)):
            with open(audio_source, "rb") as f:
                file_data = f.read()
            filename = Path(audio_source).name
        elif isinstance(audio_source, bytes):
            file_data = audio_source
            filename = "audio_stream.wav"
        else:
            raise TypeError("audio_source must be a file path (str/Path) or bytes.")

        file_tuple = (filename, file_data)
        
        response = self.client.audio.transcriptions.create(
            file=file_tuple,
            model=self.transcription_model,
        )
        return response.text

    def summarize_text(self, text: str) -> str:
        """
        Summarizes the transcription text into 1-2 sentences using Groq's Llama model.
        """
        if not text or not text.strip():
            return "No transcript available to summarize."
            
        response = self.client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": "You are a professional assistant. Summarize the provided voicemail transcript in 1-2 concise sentences. Do not converse, just provide the summary."
                },
                {
                    "role": "user",
                    "content": f"Transcript:\n{text.strip()}"
                }
            ],
            model=self.summarization_model,
        )
        summary = response.choices[0].message.content
        return summary.strip()

    def process_file(self, file_path: str, output_dir: str):
        """
        Processes a single audio file and saves the output to a text file.
        """
        path = Path(file_path)
        output_path = Path(output_dir) / f"{path.stem}.txt"
        
        try:
            transcript = self.transcribe_audio(path)
            summary = self.summarize_text(transcript)
            
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            output_content = (
                f"File: {path.name}\n"
                f"Timestamp: {timestamp}\n"
                f"Summary: {summary}\n"
                f"Transcript: {transcript}\n"
            )
            
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(output_content)
                
            logger.info(f"Successfully processed {path.name} -> {output_path.name}")
        except Exception as e:
            logger.error(f"Error processing {path.name}: {e}")

    def process_batch(self, input_dir: str, output_dir: str):
        """
        Scans an input directory for .wav and .mp3 files and processes each.
        """
        input_path = Path(input_dir)
        output_path = Path(output_dir)
        
        if not input_path.exists() or not input_path.is_dir():
            logger.error(f"Input directory does not exist: {input_dir}")
            return
            
        output_path.mkdir(parents=True, exist_ok=True)
        
        audio_files = []
        for ext in ["*.wav", "*.mp3"]:
            audio_files.extend(input_path.glob(ext))
            
        if not audio_files:
            logger.warning(f"No audio files found in {input_dir}")
            return
            
        logger.info(f"Found {len(audio_files)} audio files to process.")
        for file in audio_files:
            self.process_file(str(file), str(output_path))

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Voicemail Transcription Batch Processor")
    parser.add_argument("--input", "-i", type=str, default="input_audio", help="Input folder directory")
    parser.add_argument("--output", "-o", type=str, default="outputs", help="Output text files directory")
    
    args = parser.parse_args()
    
    try:
        manager = TranscriptionManager()
        manager.process_batch(args.input, args.output)
    except Exception as e:
        logger.error(f"Application failed to start: {e}")
