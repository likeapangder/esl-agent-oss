# ESL Agent

A local CLI-based workflow system that automates ESL (English as a Second Language) lesson planning, transcription, and post-class emails using Claude Code and local AI models.

## Features

- **Automated Transcription**: Converts lesson recordings (MP4) to text locally using `faster-whisper` and identifies speakers using `Resemblyzer`.
- **Post-Class Workflow**: Automatically drafts personalized summary emails to students based on the lesson transcript using Claude's specialized agents.
- **Student Profile Management**: Maintains and updates student progress, strengths, and areas for improvement in Markdown format.

## Prerequisites

- **Python 3.10+**
- **FFmpeg**: Required for audio/video processing.
  - Mac: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
- **Claude Code**: Anthropic's CLI tool (`npm install -g @anthropic-ai/claude-code`)

## Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/yourusername/esl-agent.git
   cd esl-agent
   ```

2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Setup environment variables:
   ```bash
   export TEACHER_EMAIL="your.email@gmail.com"
   ```

## Project Structure

- `.claude/skills/`: Contains the Claude Code skills (workflows) like `/auto-lesson`, `/transcribe`, etc.
- `students/`: Directory for student Markdown profiles. See `students/_template.md` for the required structure.
- `templates/`: Contains style guides for how Claude should format output (like emails).
- `tmp/`: Directory where media files and generated transcripts are temporarily stored (ignored by git).

## Usage

Start Claude Code in the project directory:

```bash
claude
```

Run the automated lesson post-processing workflow:

```bash
/auto-lesson path/to/lesson_recording.mp4 --to "StudentName"
```

This will:
1. Transcribe the video locally.
2. Delegate the transcript to the `/lesson-summary` sub-agent to draft an email.
3. Update the student's Markdown profile in `students/`.
4. Open the drafted email in Gmail (Chrome) ready for you to send.

## Customization

You can customize the email style by editing `templates/Master_EmailStyle_Guide.md` and adjust the prompts for the agents within the `.claude/skills/` directories.

## License

MIT License