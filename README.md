# Voicemail Transcription Demo (Phase 1)

This is a high-quality portfolio project demonstrating a serverless-ready approach to transcribing and summarizing voicemails using state-of-the-art conversational AI models via the Groq API. It operates entirely on open-source weights using zero-cost free-tier APIs.

## Phase 1 vs Phase 2 Roadmap

### Phase 1: Voicemail Transcription Demo (Current)
This phase introduces the core capabilities. It processes a batch of local audio files via a modular `TranscriptionManager` class. 
- **Core Technology**: Python, Groq (`whisper-large-v3-turbo` for transcription, `llama-3.1-8b-instant` for summarization).
- **Functionality**: Batch scans folders for `.wav` and `.mp3` files, creates transcripts and a 1-2 sentence summarization.
- **Output**: Standardized `.txt` files containing the explicit file name, exact dynamic timestamps, AI summaries, and full transcripts.

### Phase 2: Outlook Webhook Integration (Future)
The `TranscriptionManager` is specifically designed to be fully modular. The `transcribe_audio` standalone method already accepts byte streams alongside standard file paths. This guarantees a seamless transition to Webhook environments.
- **Goal**: Hook into an Outlook mailbox that receives voicemails via email. 
- **Action**: A cloud function will receive an email payload containing an audio attachment in raw bytes. It will pipe the bytes directly into the `transcribe_audio` method without creating intermediary local files.
- **Delivery**: The system will analyze the pipeline and return the standardized format payload to the webhook, which naturally replies to the user in the email thread.

## Usage

### Prerequisites
Make sure you have Python 3.10+ installed.

1. **Install Requirements**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configuration**
   Copy `.env.example` to `.env` and fill your zero-cost Groq API key:
   ```bash
   cp .env.example .env
   ```
   Add your key: `GROQ_API_KEY=your_groq_api_key_here`

3. **Running the Batch Processor**
   Place your voicemail files (`.wav` or `.mp3`) inside the automatically created `input_audio/` directory.

   Execute the main entrypoint:
   ```bash
   python main.py
   ```

   The application scans the directory entirely and produces your standard `.txt` outputs to the `outputs/` folder.
