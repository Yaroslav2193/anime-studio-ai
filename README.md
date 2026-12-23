# Anime Studio AI

Starter Telegram bot for collaboratively developing an original 2D anime.

## Features in this starter
- Telegram bot menu and project creation
- SQLite storage for project records
- AI-assisted character profile drafting
- AI brainstorming for story and scenes
- Short (~2 s, silent) video clips via `/video`, using a free Hugging Face Space

## Not included yet
This first version does **not** generate images, voices, or finished episodes.
Those require separate image/video/audio provider integrations and will be added after
the bot is running reliably.

## Environment variables
- `TELEGRAM_BOT_TOKEN` — token from BotFather
- `OPENAI_API_KEY` — API key from OpenAI Platform
- `OPENAI_MODEL` — model name enabled for your API account
- `DB_PATH` — SQLite database path (use persistent storage in production)
- `HF_TOKEN` — optional free Hugging Face token; raises the daily video quota
- `VIDEO_SPACE` — optional, defaults to `Lightricks/ltx-video-distilled`

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill .env with your own secrets
python main.py
```

## Deploy to Railway
1. Push this repository to a private GitHub repository.
2. In Railway, create a service from the GitHub repository.
3. Add the environment variables in the Railway service Variables tab.
4. Attach a persistent volume and set `DB_PATH` to a file on that volume.
5. Deploy and check the logs.

Never commit `.env`, Telegram bot tokens, or API keys.
