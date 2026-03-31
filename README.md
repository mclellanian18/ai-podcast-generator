# Auto-Podcast Generator

One-click system that fetches daily news via RSS, generates a podcast script, converts it to speech, and saves the result as a timestamped MP3.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run with defaults (world news, gTTS)
python podcast_generator.py

# Output → ./output/podcast_2026-03-14.mp3
```

## Setup

### Required Dependencies
```bash
pip install feedparser requests beautifulsoup4 gTTS PyYAML
```

### Optional: Better TTS Voices

**ElevenLabs** (highest quality):
```bash
export ELEVENLABS_API_KEY="your-key-here"
python podcast_generator.py --tts elevenlabs
```

**Google Cloud TTS**:
```bash
export GOOGLE_APPLICATION_CREDENTIALS="/path/to/service-account.json"
pip install google-cloud-texttospeech
python podcast_generator.py --tts google_cloud
```

**pyttsx3** (offline, no API key):
```bash
pip install pyttsx3 pydub
python podcast_generator.py --tts pyttsx3
```

### Optional: NewsAPI Fallback
```bash
export NEWSAPI_KEY="your-key-here"
```
Used automatically if RSS feeds return fewer than 3 articles.

## Usage Examples

```bash
# Multiple categories
python podcast_generator.py --categories tech world science

# Custom feed config
python podcast_generator.py --config feeds.yaml --categories world tech

# More articles, custom name
python podcast_generator.py --max-articles 15 --name "Ian's Morning Brief"

# Save to specific folder + desktop notification
python podcast_generator.py --output-dir ~/Podcasts --notify desktop

# Full example
python podcast_generator.py \
  --categories tech business \
  --tts elevenlabs \
  --max-articles 12 \
  --output-dir ./episodes \
  --name "Tech & Markets Today" \
  --notify desktop \
  --verbose
```

## CLI Options

| Flag | Default | Description |
|------|---------|-------------|
| `--categories`, `-c` | `world` | News categories: world, tech, business, sports, science |
| `--config` | *(built-in feeds)* | Path to a YAML file with custom RSS feeds |
| `--tts`, `-t` | `gtts` | TTS engine: gtts, elevenlabs, google_cloud, pyttsx3 |
| `--max-articles`, `-m` | `10` | Max articles to include |
| `--output-dir`, `-o` | `./output` | Where to save MP3 and script files |
| `--name`, `-n` | `The Daily Byte` | Podcast name used in intro/outro |
| `--notify` | *(none)* | Post-generation action: desktop, dropbox |
| `--verbose`, `-v` | off | Debug logging |

## Custom Feeds (feeds.yaml)

Edit `feeds.yaml` to add your own sources:

```yaml
gaming:
  - name: "IGN"
    url: "https://feeds.feedburner.com/ign/all"
  - name: "Kotaku"
    url: "https://kotaku.com/rss"
```

Then: `python podcast_generator.py --config feeds.yaml --categories gaming`

## Scheduling (Cron / Task Scheduler)

**Linux/macOS** — add to crontab (`crontab -e`):
```
0 7 * * * cd /path/to/auto-podcast && python podcast_generator.py --output-dir ~/Podcasts 2>&1 >> ~/podcast.log
```

**Windows** — Task Scheduler:
1. Create a Basic Task → Daily at 7:00 AM
2. Action: Start a program → `python`
3. Arguments: `C:\path\to\podcast_generator.py --output-dir C:\Users\Ian\Podcasts`

## Output

Each run produces two files in the output directory:
- `podcast_YYYY-MM-DD.mp3` — the audio file
- `script_YYYY-MM-DD.txt` — the text script (useful for show notes)

## Environment Variables

| Variable | Required For |
|----------|-------------|
| `ELEVENLABS_API_KEY` | ElevenLabs TTS |
| `ELEVENLABS_VOICE_ID` | Custom ElevenLabs voice |
| `GOOGLE_APPLICATION_CREDENTIALS` | Google Cloud TTS |
| `NEWSAPI_KEY` | NewsAPI.org fallback |
| `DROPBOX_ACCESS_TOKEN` | Dropbox upload |
