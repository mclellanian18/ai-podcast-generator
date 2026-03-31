#!/usr/bin/env python3
"""
Auto-Podcast Generator
======================
One-click system that fetches daily news via RSS, generates a podcast script,
converts it to speech, and saves the result as a timestamped MP3.

Usage:
    python podcast_generator.py                         # Default: world news
    python podcast_generator.py --categories tech world # Multiple categories
    python podcast_generator.py --config feeds.yaml     # Custom feed config
    python podcast_generator.py --tts elevenlabs        # Use ElevenLabs TTS
    python podcast_generator.py --max-articles 8        # Limit article count
"""

import argparse
import datetime
import hashlib
import json
import logging
import os
import re
import sys
import textwrap
import time
from pathlib import Path
from typing import Optional

import feedparser
import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("auto-podcast")

# ---------------------------------------------------------------------------
# Default RSS feeds organised by category
# ---------------------------------------------------------------------------
DEFAULT_FEEDS: dict[str, list[dict]] = {
    "world": [
        {"name": "BBC World",        "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
        {"name": "Reuters World",    "url": "https://www.rss-bridge.org/bridge01/?action=display&bridge=Reuters&feed=world&format=Atom"},
        {"name": "The Guardian",     "url": "https://www.theguardian.com/world/rss"},
        {"name": "NPR News",        "url": "https://feeds.npr.org/1001/rss.xml"},
        {"name": "Al Jazeera",      "url": "https://www.aljazeera.com/xml/rss/all.xml"},
    ],
    "tech": [
        {"name": "Ars Technica",    "url": "https://feeds.arstechnica.com/arstechnica/index"},
        {"name": "TechCrunch",      "url": "https://techcrunch.com/feed/"},
        {"name": "The Verge",       "url": "https://www.theverge.com/rss/index.xml"},
        {"name": "Hacker News",     "url": "https://hnrss.org/frontpage"},
        {"name": "Wired",           "url": "https://www.wired.com/feed/rss"},
    ],
    "business": [
        {"name": "CNBC",            "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"},
        {"name": "Bloomberg",       "url": "https://feeds.bloomberg.com/markets/news.rss"},
        {"name": "Financial Times",  "url": "https://www.ft.com/?format=rss"},
        {"name": "MarketWatch",     "url": "https://feeds.marketwatch.com/marketwatch/topstories/"},
    ],
    "sports": [
        {"name": "ESPN",            "url": "https://www.espn.com/espn/rss/news"},
        {"name": "BBC Sport",       "url": "https://feeds.bbci.co.uk/sport/rss.xml"},
    ],
    "science": [
        {"name": "Nature",          "url": "https://www.nature.com/nature.rss"},
        {"name": "Science Daily",   "url": "https://www.sciencedaily.com/rss/all.xml"},
        {"name": "NASA",            "url": "https://www.nasa.gov/rss/dyn/breaking_news.rss"},
    ],
    "health": [
        {"name": "Kaiser Health News", "url": "https://khn.org/feed/"},
        {"name": "STAT News",          "url": "https://www.statnews.com/feed/"},
        {"name": "Medical News Today", "url": "https://www.medicalnewstoday.com/rss/"},
        {"name": "WebMD",              "url": "https://rssfeeds.webmd.com/rss/rss.aspx?RSSSource=RSS_PUBLIC"},
        {"name": "Health Day",         "url": "https://consumer.healthday.com/rss/"},
    ],
    "wny_health": [
        # Western New York local news sources — filtered to health/medical topics
        {
            "name": "Buffalo News",
            "url": "https://buffalonews.com/news/rss.xml",
            "keywords": [
                "health", "hospital", "medical", "doctor", "patient", "clinic",
                "Kaleida", "ECMC", "Roswell", "Catholic Health", "UBMD",
                "nursing", "nurse", "surgery", "cancer", "mental health",
                "insurance", "Medicaid", "Medicare", "vaccine", "opioid",
                "addiction", "Erie County", "healthcare"
            ],
        },
        {
            "name": "WGRZ Buffalo",
            "url": "https://www.wgrz.com/feeds/syndication/rss/news",
            "keywords": [
                "health", "hospital", "medical", "doctor", "patient", "clinic",
                "Kaleida", "ECMC", "Roswell", "Catholic Health", "UBMD",
                "healthcare", "cancer", "mental health", "vaccine", "opioid"
            ],
        },
        {
            "name": "WIVB Buffalo",
            "url": "https://www.wivb.com/feed/",
            "keywords": [
                "health", "hospital", "medical", "doctor", "patient",
                "healthcare", "clinic", "cancer", "mental health", "Roswell",
                "Kaleida", "ECMC", "Catholic Health", "UBMD", "vaccine"
            ],
        },
        {
            "name": "WKBW Buffalo",
            "url": "https://www.wkbw.com/rss/news",
            "keywords": [
                "health", "hospital", "medical", "doctor", "patient",
                "healthcare", "clinic", "cancer", "mental health", "Roswell",
                "Kaleida", "ECMC", "Catholic Health", "vaccine"
            ],
        },
        {
            "name": "Roswell Park Cancer Institute",
            "url": "https://www.roswellpark.org/rss/news/all",
        },
        {
            "name": "Spectrum News Buffalo",
            "url": "https://spectrumnews1.com/ny/buffalo/feed/",
            "keywords": [
                "health", "hospital", "medical", "doctor", "patient",
                "healthcare", "clinic", "cancer", "mental health", "vaccine"
            ],
        },
    ],
}

# Human-readable labels for categories (used in scripts and UI)
CATEGORY_LABELS: dict[str, str] = {
    "world":      "World",
    "tech":       "Technology",
    "business":   "Business",
    "sports":     "Sports",
    "science":    "Science",
    "health":     "Healthcare",
    "wny_health": "Western New York Healthcare",
}

# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def load_yaml_config(path: str) -> dict[str, list[dict]]:
    """Load a YAML config file mapping categories to feed lists."""
    try:
        import yaml
    except ImportError:
        log.error("PyYAML is required to load YAML configs: pip install pyyaml")
        sys.exit(1)
    with open(path) as f:
        data = yaml.safe_load(f)
    # Validate structure
    if not isinstance(data, dict):
        raise ValueError("Config must be a mapping of category -> list of feeds")
    for cat, feeds in data.items():
        if not isinstance(feeds, list):
            raise ValueError(f"Category '{cat}' must map to a list of feeds")
        for feed in feeds:
            if "url" not in feed:
                raise ValueError(f"Each feed in '{cat}' must have a 'url' key")
            feed.setdefault("name", feed["url"])
    return data


def get_feeds(categories: list[str], config_path: Optional[str] = None) -> dict[str, list[dict]]:
    """Return the feed dict filtered to requested categories."""
    if config_path:
        all_feeds = load_yaml_config(config_path)
    else:
        all_feeds = DEFAULT_FEEDS

    selected = {}
    for cat in categories:
        cat_lower = cat.lower()
        if cat_lower in all_feeds:
            selected[cat_lower] = all_feeds[cat_lower]
        else:
            log.warning(f"Category '{cat}' not found. Available: {list(all_feeds.keys())}")
    if not selected:
        log.warning("No valid categories selected — falling back to 'world'.")
        selected["world"] = all_feeds.get("world", DEFAULT_FEEDS["world"])
    return selected

# ---------------------------------------------------------------------------
# 1. Fetch news from RSS feeds
# ---------------------------------------------------------------------------

def _build_feed_headers(feed_info: dict) -> dict:
    """
    Build HTTP headers for a feed, including authentication if configured.

    Supported auth fields on a feed_info dict:
        auth_type  – "api_key", "bearer", "cookie", "basic", or "header"
        auth_value – the token / key / cookie string / user:pass
        auth_header – (optional) custom header name for auth_type="header"
                      For api_key: the query-param name or header name
    """
    headers = {
        "User-Agent": "AutoPodcastBot/1.0 (educational; +https://github.com/auto-podcast)"
    }

    auth_type = feed_info.get("auth_type", "").strip().lower()
    auth_value = feed_info.get("auth_value", "").strip()

    if not auth_type or not auth_value:
        return headers

    if auth_type == "bearer":
        headers["Authorization"] = f"Bearer {auth_value}"
    elif auth_type == "api_key":
        # Some services accept the key as a custom header
        header_name = feed_info.get("auth_header", "X-Api-Key").strip()
        headers[header_name] = auth_value
    elif auth_type == "cookie":
        headers["Cookie"] = auth_value
    elif auth_type == "basic":
        import base64
        encoded = base64.b64encode(auth_value.encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    elif auth_type == "header":
        # Fully custom header, e.g. auth_header="X-WSJ-Token"
        header_name = feed_info.get("auth_header", "Authorization").strip()
        headers[header_name] = auth_value

    return headers


def _build_feed_url(feed_info: dict) -> str:
    """
    If auth_type is 'query_param', append the key to the URL as a query parameter.
    Otherwise return the URL unchanged.
    """
    url = feed_info["url"]
    auth_type = feed_info.get("auth_type", "").strip().lower()
    auth_value = feed_info.get("auth_value", "").strip()

    if auth_type == "query_param" and auth_value:
        param_name = feed_info.get("auth_header", "api_key").strip()
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}{param_name}={auth_value}"

    return url


def fetch_rss_articles(feeds: dict[str, list[dict]], max_articles: int = 10) -> list[dict]:
    """
    Parse RSS feeds and return a deduplicated list of articles sorted by date.
    Each article dict: {title, summary, link, source, category, published}

    Feeds can include authentication info — see _build_feed_headers().
    """
    seen_titles: set[str] = set()
    articles: list[dict] = []

    for category, feed_list in feeds.items():
        for feed_info in feed_list:
            url = _build_feed_url(feed_info)
            name = feed_info.get("name", url)
            headers = _build_feed_headers(feed_info)
            log.info(f"Fetching RSS: {name} ({url[:80]}...)")

            try:
                resp = requests.get(url, headers=headers, timeout=15)
                resp.raise_for_status()
                parsed = feedparser.parse(resp.content)
            except requests.RequestException as e:
                log.warning(f"Failed to fetch {name}: {e}")
                continue
            except Exception as e:
                log.warning(f"Failed to parse {name}: {e}")
                continue

            if parsed.bozo and not parsed.entries:
                log.warning(f"Malformed feed from {name}, skipping.")
                continue

            # Keyword filter: if the feed specifies keywords, only keep
            # articles whose title or summary contains at least one keyword.
            feed_keywords = [kw.lower() for kw in feed_info.get("keywords", [])]

            for entry in parsed.entries[:10]:  # Check top 10 to fill quota after filtering
                title = entry.get("title", "").strip()
                if not title:
                    continue

                # Deduplicate by normalised title hash
                title_hash = hashlib.md5(title.lower().encode()).hexdigest()
                if title_hash in seen_titles:
                    continue

                # Apply keyword filter if configured for this feed
                if feed_keywords:
                    text_to_check = (title + " " + entry.get("summary", "")).lower()
                    if not any(kw in text_to_check for kw in feed_keywords):
                        continue

                seen_titles.add(title_hash)

                # Extract summary — prefer content, fall back to summary
                summary = ""
                if "content" in entry and entry["content"]:
                    summary = entry["content"][0].get("value", "")
                if not summary:
                    summary = entry.get("summary", entry.get("description", ""))

                # Strip HTML from summary
                if summary:
                    summary = BeautifulSoup(summary, "html.parser").get_text(separator=" ", strip=True)
                    # Truncate very long summaries
                    if len(summary) > 600:
                        summary = summary[:597] + "..."

                link = entry.get("link", "")
                published = entry.get("published_parsed") or entry.get("updated_parsed")
                pub_dt = datetime.datetime(*published[:6]) if published else datetime.datetime.now()

                articles.append({
                    "title": title,
                    "summary": summary,
                    "link": link,
                    "source": name,
                    "category": category,
                    "published": pub_dt,
                })

    # Sort by publish date (newest first) and limit
    articles.sort(key=lambda a: a["published"], reverse=True)
    articles = articles[:max_articles]

    log.info(f"Collected {len(articles)} articles after deduplication.")
    return articles


def fetch_full_article(url: str, timeout: int = 10, extra_headers: dict | None = None) -> str:
    """
    Attempt to fetch and extract the main text of a full article.
    Used as a fallback when RSS summary is too short.
    Accepts optional extra_headers for paywalled sources.
    """
    headers = {
        "User-Agent": "AutoPodcastBot/1.0 (educational; +https://github.com/auto-podcast)"
    }
    if extra_headers:
        headers.update(extra_headers)
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # Remove script/style/nav elements
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
            tag.decompose()

        # Try common article containers
        article = soup.find("article") or soup.find("div", class_=re.compile(r"article|story|content|post"))
        if article:
            text = article.get_text(separator=" ", strip=True)
        else:
            # Fallback: grab all paragraphs
            paragraphs = soup.find_all("p")
            text = " ".join(p.get_text(strip=True) for p in paragraphs)

        # Clean up whitespace
        text = re.sub(r"\s+", " ", text).strip()
        return text[:2000] if text else ""
    except Exception as e:
        log.debug(f"Could not fetch full article {url}: {e}")
        return ""


def enrich_articles(articles: list[dict], min_summary_len: int = 100) -> list[dict]:
    """Fetch full text for articles whose RSS summary is too short."""
    for art in articles:
        if len(art["summary"]) < min_summary_len and art["link"]:
            log.info(f"Fetching full article: {art['title'][:60]}...")
            full_text = fetch_full_article(art["link"])
            if full_text and len(full_text) > len(art["summary"]):
                art["summary"] = full_text[:600]
            time.sleep(0.5)  # Rate limiting
    return articles

# ---------------------------------------------------------------------------
# 2. Generate podcast script
# ---------------------------------------------------------------------------

def generate_script(articles: list[dict], date_str: str, podcast_name: str = "The Daily Byte") -> str:
    """
    Turn a list of articles into a natural-sounding podcast script
    suitable for TTS (approximately 5-10 minutes of audio).
    """
    today_nice = datetime.datetime.strptime(date_str, "%Y-%m-%d").strftime("%A, %B %d, %Y")

    lines: list[str] = []

    # --- INTRO ---
    lines.append(f"Welcome to {podcast_name}, your AI-powered daily news briefing.")
    lines.append(f"Today is {today_nice}. Here's what's making headlines.\n")

    # Group articles by category for a structured show
    from collections import OrderedDict
    grouped: OrderedDict[str, list[dict]] = OrderedDict()
    for art in articles:
        grouped.setdefault(art["category"], []).append(art)

    segment_num = 0
    for category, cat_articles in grouped.items():
        segment_num += 1
        cat_label = CATEGORY_LABELS.get(category, category.replace("_", " ").title())
        lines.append(f"--- Segment {segment_num}: {cat_label} News ---\n")
        lines.append(f"Let's turn to {cat_label.lower()} news.\n")

        for i, art in enumerate(cat_articles, 1):
            title = art["title"]
            source = art["source"]
            summary = art["summary"]

            # Natural transition phrases
            if i == 1:
                transition = "First up,"
            elif i == len(cat_articles):
                transition = "And finally in this segment,"
            else:
                transitions = ["Next,", "Moving on,", "Also in the news,", "In other developments,"]
                transition = transitions[(i - 2) % len(transitions)]

            lines.append(f"{transition} from {source}:")
            lines.append(f"{title}.")
            if summary:
                # Clean up the summary for spoken delivery
                clean_summary = re.sub(r"\s+", " ", summary).strip()
                # Limit to ~3 sentences for pacing
                sentences = re.split(r"(?<=[.!?])\s+", clean_summary)
                spoken_summary = " ".join(sentences[:3])
                lines.append(f"{spoken_summary}\n")
            else:
                lines.append("")

    # --- OUTRO ---
    lines.append("--- Wrap-Up ---\n")
    lines.append(
        f"That's your briefing for {today_nice}. "
        f"We covered {len(articles)} stories across {len(grouped)} categories today."
    )
    lines.append(
        f"Thanks for listening to {podcast_name}. "
        "Stay informed, stay curious, and we'll see you next time."
    )

    script = "\n".join(lines)

    # Estimate duration (average speaking rate ~150 words/minute)
    word_count = len(script.split())
    est_minutes = word_count / 150
    log.info(f"Script generated: {word_count} words, estimated {est_minutes:.1f} minutes of audio.")

    return script

# ---------------------------------------------------------------------------
# 3. Text-to-Speech conversion
# ---------------------------------------------------------------------------

def tts_gtts(script: str, output_path: str, **kwargs) -> str:
    """Convert script to MP3 using Google Translate TTS (free, no API key)."""
    from gtts import gTTS

    log.info("Generating audio with gTTS...")
    tts = gTTS(text=script, lang="en", slow=False)
    tts.save(output_path)
    log.info(f"Audio saved: {output_path}")
    return output_path


def _split_text_at_sentences(text: str, max_chars: int = 4500) -> list[str]:
    """Split text into chunks at sentence boundaries, respecting max_chars."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) + 1 > max_chars:
            if current:
                chunks.append(current.strip())
            # If a single sentence exceeds max_chars, include it anyway
            current = sentence
        else:
            current = (current + " " + sentence).strip()
    if current:
        chunks.append(current.strip())
    return chunks if chunks else [text]


def tts_elevenlabs(script: str, output_path: str, **kwargs) -> str:
    """
    Convert script to MP3 using ElevenLabs API (high-quality voices).

    Accepts API key either as a kwarg or via environment variable.
    kwargs:
        api_key   – ElevenLabs API key (overrides env var)
        voice_id  – Voice ID (overrides env var)
        model_id  – Model ID (overrides env var)

    Environment variables (used as fallback):
        ELEVENLABS_API_KEY   (required) Your ElevenLabs API key.
        ELEVENLABS_VOICE_ID  (optional) A voice ID from your ElevenLabs account.
                             Defaults to built-in "Brian" voice.
        ELEVENLABS_MODEL     (optional) Model ID. Defaults to eleven_multilingual_v2.
                             Options: eleven_v3, eleven_multilingual_v2,
                                      eleven_flash_v2_5, eleven_turbo_v2_5
    """
    # Accept API key from kwarg (UI input) or fall back to env var
    api_key = (kwargs.get("api_key") or os.environ.get("ELEVENLABS_API_KEY", "")).strip()
    if not api_key:
        raise EnvironmentError(
            "ElevenLabs API key not provided. Either paste it in the "
            "API Key field in the UI, or set the environment variable:\n"
            "  Windows:  setx ELEVENLABS_API_KEY your-key-here\n"
            "  Mac/Linux: export ELEVENLABS_API_KEY=your-key-here"
        )

    # Voice ID — accept from kwarg, env var, or default to "Brian"
    voice_id = (kwargs.get("voice_id") or os.environ.get("ELEVENLABS_VOICE_ID", "nPczCjzI2devNBz1zQrb")).strip()

    # Model — accept from kwarg, env var, or default to multilingual_v2
    model_id = (kwargs.get("model_id") or os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")).strip()

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"

    # Split at sentence boundaries so chunks sound natural
    chunks = _split_text_at_sentences(script, max_chars=4500)

    log.info(f"Generating audio with ElevenLabs — model={model_id}, "
             f"voice={voice_id}, chunks={len(chunks)}")

    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
    }

    audio_parts = []
    for idx, chunk in enumerate(chunks):
        payload = {
            "text": chunk,
            "model_id": model_id,
            "voice_settings": {
                "stability": 0.50,
                "similarity_boost": 0.75,
                "style": 0.0,
                "use_speaker_boost": True,
            },
        }

        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                resp = requests.post(url, json=payload, headers=headers, timeout=120)
            except requests.RequestException as e:
                log.error(f"ElevenLabs request failed (chunk {idx+1}): {e}")
                raise RuntimeError(f"Could not reach ElevenLabs API: {e}") from e

            if resp.status_code == 200:
                break
            elif resp.status_code == 401:
                # Surface the real error — bad key, expired, etc.
                detail = _elevenlabs_error_detail(resp)
                raise RuntimeError(
                    f"ElevenLabs authentication failed (401): {detail}\n"
                    "Check that ELEVENLABS_API_KEY is correct and active."
                )
            elif resp.status_code == 422:
                detail = _elevenlabs_error_detail(resp)
                raise RuntimeError(
                    f"ElevenLabs rejected the request (422): {detail}\n"
                    "This usually means the voice ID or model ID is invalid."
                )
            elif resp.status_code == 429:
                if attempt < max_retries:
                    wait = 15 * (attempt + 1)
                    log.warning(f"ElevenLabs rate limit (429) — waiting {wait}s "
                                f"(retry {attempt+1}/{max_retries})...")
                    time.sleep(wait)
                else:
                    detail = _elevenlabs_error_detail(resp)
                    raise RuntimeError(
                        f"ElevenLabs rate limit exceeded after {max_retries} retries: {detail}"
                    )
            else:
                detail = _elevenlabs_error_detail(resp)
                raise RuntimeError(
                    f"ElevenLabs returned HTTP {resp.status_code}: {detail}"
                )

        audio_parts.append(resp.content)
        log.info(f"  Chunk {idx+1}/{len(chunks)} complete "
                 f"({len(resp.content) / 1024:.0f} KB)")

        if idx < len(chunks) - 1:
            time.sleep(1)  # Gentle pacing between chunks

    with open(output_path, "wb") as f:
        for part in audio_parts:
            f.write(part)

    log.info(f"Audio saved: {output_path}")
    return output_path


def _elevenlabs_error_detail(resp: requests.Response) -> str:
    """Extract a human-readable error message from an ElevenLabs API response."""
    try:
        body = resp.json()
        # ElevenLabs returns {"detail": {...}} or {"detail": "string"}
        detail = body.get("detail", body)
        if isinstance(detail, dict):
            return detail.get("message", json.dumps(detail))
        return str(detail)
    except Exception:
        return resp.text[:300] if resp.text else f"(no response body, status {resp.status_code})"


def tts_google_cloud(script: str, output_path: str, **kwargs) -> str:
    """
    Convert script to MP3 using Google Cloud Text-to-Speech.
    Requires GOOGLE_APPLICATION_CREDENTIALS environment variable pointing
    to a service-account JSON file.
    """
    try:
        from google.cloud import texttospeech
    except ImportError:
        raise ImportError(
            "google-cloud-texttospeech is required: "
            "pip install google-cloud-texttospeech"
        )

    client = texttospeech.TextToSpeechClient()

    # Google Cloud TTS has a 5000-byte limit per request
    max_bytes = 4800
    chunks = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", script):
        if len((current + " " + sentence).encode("utf-8")) > max_bytes:
            if current:
                chunks.append(current)
            current = sentence
        else:
            current = (current + " " + sentence).strip()
    if current:
        chunks.append(current)

    log.info(f"Generating audio with Google Cloud TTS ({len(chunks)} chunk(s))...")

    audio_parts = []
    for chunk in chunks:
        synthesis_input = texttospeech.SynthesisInput(text=chunk)
        voice = texttospeech.VoiceSelectionParams(
            language_code="en-US",
            name="en-US-Neural2-J",
            ssml_gender=texttospeech.SsmlVoiceGender.MALE,
        )
        audio_config = texttospeech.AudioConfig(
            audio_encoding=texttospeech.AudioEncoding.MP3,
            speaking_rate=1.0,
            pitch=0.0,
        )
        response = client.synthesize_speech(
            input=synthesis_input, voice=voice, audio_config=audio_config
        )
        audio_parts.append(response.audio_content)

    with open(output_path, "wb") as f:
        for part in audio_parts:
            f.write(part)

    log.info(f"Audio saved: {output_path}")
    return output_path


def tts_pyttsx3(script: str, output_path: str, **kwargs) -> str:
    """Convert script to audio using pyttsx3 (offline, system voices)."""
    import pyttsx3

    log.info("Generating audio with pyttsx3 (offline)...")
    engine = pyttsx3.init()
    engine.setProperty("rate", 160)
    engine.setProperty("volume", 0.95)

    # pyttsx3 saves to wav/mp3 depending on platform
    wav_path = output_path.replace(".mp3", ".wav")
    engine.save_to_file(script, wav_path)
    engine.runAndWait()

    # Convert WAV to MP3 if pydub is available
    if wav_path != output_path:
        try:
            from pydub import AudioSegment
            audio = AudioSegment.from_wav(wav_path)
            audio.export(output_path, format="mp3")
            os.remove(wav_path)
        except ImportError:
            log.warning("pydub not installed — output is WAV instead of MP3.")
            output_path = wav_path

    log.info(f"Audio saved: {output_path}")
    return output_path


TTS_ENGINES = {
    "gtts": tts_gtts,
    "elevenlabs": tts_elevenlabs,
    "google_cloud": tts_google_cloud,
    "pyttsx3": tts_pyttsx3,
}

# ---------------------------------------------------------------------------
# 4. Notification / post-processing
# ---------------------------------------------------------------------------

def notify_completion(output_path: str, notify_method: Optional[str] = None):
    """Optional notification after podcast is generated."""
    abs_path = os.path.abspath(output_path)
    file_size = os.path.getsize(abs_path) / (1024 * 1024)

    log.info(f"Podcast ready: {abs_path} ({file_size:.1f} MB)")

    if notify_method == "desktop":
        try:
            # Cross-platform desktop notification
            if sys.platform == "darwin":
                os.system(f'osascript -e \'display notification "Podcast ready: {abs_path}" with title "Auto-Podcast"\'')
            elif sys.platform == "linux":
                os.system(f'notify-send "Auto-Podcast" "Podcast ready: {abs_path}"')
            elif sys.platform == "win32":
                # Requires win10toast: pip install win10toast
                try:
                    from win10toast import ToastNotifier
                    ToastNotifier().show_toast("Auto-Podcast", f"Ready: {abs_path}", duration=5)
                except ImportError:
                    log.info("Install win10toast for Windows notifications.")
        except Exception as e:
            log.debug(f"Desktop notification failed: {e}")

    elif notify_method == "dropbox":
        dropbox_token = os.environ.get("DROPBOX_ACCESS_TOKEN")
        if dropbox_token:
            try:
                import dropbox
                dbx = dropbox.Dropbox(dropbox_token)
                dest = f"/Podcasts/{os.path.basename(abs_path)}"
                with open(abs_path, "rb") as f:
                    dbx.files_upload(f.read(), dest)
                log.info(f"Uploaded to Dropbox: {dest}")
            except ImportError:
                log.warning("dropbox package not installed.")
            except Exception as e:
                log.warning(f"Dropbox upload failed: {e}")
        else:
            log.warning("DROPBOX_ACCESS_TOKEN not set — skipping upload.")

# ---------------------------------------------------------------------------
# 5. Fallback: NewsAPI.org
# ---------------------------------------------------------------------------

def fetch_newsapi_articles(categories: list[str], max_articles: int = 10) -> list[dict]:
    """
    Fallback: fetch articles from NewsAPI.org when RSS fails.
    Requires NEWSAPI_KEY environment variable.
    """
    api_key = os.environ.get("NEWSAPI_KEY")
    if not api_key:
        log.warning("NEWSAPI_KEY not set — cannot use NewsAPI fallback.")
        return []

    articles = []
    for category in categories:
        # NewsAPI categories: business, entertainment, general, health, science, sports, technology
        api_cat = {
            "world": "general",
            "tech": "technology",
            "business": "business",
            "sports": "sports",
            "science": "science",
        }.get(category, "general")

        url = "https://newsapi.org/v2/top-headlines"
        params = {
            "apiKey": api_key,
            "category": api_cat,
            "language": "en",
            "pageSize": max_articles,
        }
        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            for item in data.get("articles", []):
                articles.append({
                    "title": item.get("title", ""),
                    "summary": item.get("description", "") or item.get("content", "") or "",
                    "link": item.get("url", ""),
                    "source": item.get("source", {}).get("name", "NewsAPI"),
                    "category": category,
                    "published": datetime.datetime.now(),
                })
        except Exception as e:
            log.warning(f"NewsAPI request failed for '{category}': {e}")

    return articles[:max_articles]

# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_pipeline(args: argparse.Namespace) -> str:
    """Execute the full podcast generation pipeline and return the output path."""

    date_str = datetime.date.today().strftime("%Y-%m-%d")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = str(output_dir / f"podcast_{date_str}.mp3")

    log.info(f"=== Auto-Podcast Generator — {date_str} ===")
    log.info(f"Categories: {args.categories}")
    log.info(f"TTS engine: {args.tts}")
    log.info(f"Output: {output_path}")

    # Step 1: Fetch news
    log.info("--- Step 1: Fetching news from RSS feeds ---")
    feeds = get_feeds(args.categories, args.config)
    articles = fetch_rss_articles(feeds, max_articles=args.max_articles)

    # Fallback to NewsAPI if RSS returned too few articles
    if len(articles) < 3:
        log.warning(f"Only {len(articles)} articles from RSS — trying NewsAPI fallback...")
        api_articles = fetch_newsapi_articles(args.categories, args.max_articles)
        articles.extend(api_articles)
        articles = articles[: args.max_articles]

    if not articles:
        log.error("No articles found from any source. Aborting.")
        sys.exit(1)

    # Enrich short summaries with full article text
    articles = enrich_articles(articles)

    # Step 2: Generate script
    log.info("--- Step 2: Generating podcast script ---")
    script = generate_script(articles, date_str, podcast_name=args.name)

    # Optionally save the script
    script_path = str(output_dir / f"script_{date_str}.txt")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(script)
    log.info(f"Script saved: {script_path}")

    # Step 3: Convert to audio
    log.info("--- Step 3: Converting script to audio ---")
    tts_func = TTS_ENGINES.get(args.tts)
    if not tts_func:
        log.error(f"Unknown TTS engine: {args.tts}. Available: {list(TTS_ENGINES.keys())}")
        sys.exit(1)

    try:
        output_path = tts_func(script, output_path)
    except Exception as e:
        log.error(f"TTS failed with {args.tts}: {e}")
        if args.tts != "gtts":
            log.info("Falling back to gTTS...")
            try:
                output_path = tts_gtts(script, output_path)
            except Exception as e2:
                log.error(f"gTTS fallback also failed: {e2}")
                sys.exit(1)
        else:
            sys.exit(1)

    # Step 4: Notify / upload
    log.info("--- Step 4: Post-processing ---")
    notify_completion(output_path, args.notify)

    log.info("=== Done! ===")
    return output_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auto-Podcast Generator — fetch news, build a script, speak it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Examples:
              python podcast_generator.py
              python podcast_generator.py --categories tech science --tts elevenlabs
              python podcast_generator.py --config feeds.yaml --max-articles 15
              python podcast_generator.py --tts google_cloud --notify desktop

            Environment variables:
              ELEVENLABS_API_KEY      API key for ElevenLabs TTS
              ELEVENLABS_VOICE_ID     Voice ID for ElevenLabs (optional)
              GOOGLE_APPLICATION_CREDENTIALS  Path to Google Cloud service-account JSON
              NEWSAPI_KEY             API key for NewsAPI.org fallback
              DROPBOX_ACCESS_TOKEN    Token for Dropbox upload (with --notify dropbox)
        """),
    )
    parser.add_argument(
        "--categories", "-c",
        nargs="+",
        default=["world"],
        help="News categories to include (default: world). "
             f"Built-in: {list(DEFAULT_FEEDS.keys())}",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to a YAML config file with custom RSS feeds.",
    )
    parser.add_argument(
        "--tts", "-t",
        choices=list(TTS_ENGINES.keys()),
        default="gtts",
        help="Text-to-speech engine (default: gtts).",
    )
    parser.add_argument(
        "--max-articles", "-m",
        type=int,
        default=10,
        help="Maximum number of articles to include (default: 10).",
    )
    parser.add_argument(
        "--output-dir", "-o",
        type=str,
        default="./output",
        help="Directory to save output files (default: ./output).",
    )
    parser.add_argument(
        "--name", "-n",
        type=str,
        default="The Daily Byte",
        help="Podcast name used in the intro/outro.",
    )
    parser.add_argument(
        "--notify",
        choices=["desktop", "dropbox"],
        default=None,
        help="Notification method after generation.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    try:
        output = run_pipeline(args)
        print(f"\nPodcast saved to: {output}")
    except KeyboardInterrupt:
        log.info("Interrupted by user.")
        sys.exit(130)
    except Exception as e:
        log.error(f"Unexpected error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
