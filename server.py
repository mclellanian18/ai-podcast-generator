#!/usr/bin/env python3
"""
Auto-Podcast Web Server
=======================
Flask backend that wraps the podcast generation pipeline and serves
a browser-based UI. Open http://localhost:5000 in your browser.

Usage:
    python server.py
    python server.py --port 8080
    python server.py --host 0.0.0.0   # LAN access
"""

import argparse
import datetime
import json
import logging
import os
import queue
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory, abort

# Import the core pipeline functions from the existing module
from podcast_generator import (
    CATEGORY_LABELS,
    DEFAULT_FEEDS,
    TTS_ENGINES,
    enrich_articles,
    fetch_newsapi_articles,
    fetch_rss_articles,
    generate_script,
    get_feeds,
)

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------
app = Flask(__name__, static_folder="static")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("auto-podcast-server")

OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# Job tracking  (in-memory — fine for a single-user local tool)
# ---------------------------------------------------------------------------
jobs: dict[str, dict] = {}
# Each job: {id, status, progress, message, result_file, script, articles, error, created}


def update_job(job_id: str, **kwargs):
    if job_id in jobs:
        jobs[job_id].update(kwargs)


# ---------------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------------

def run_generation(job_id: str, categories: list[str], tts_engine: str,
                   max_articles: int, podcast_name: str, config_path: str | None,
                   tts_kwargs: dict | None = None,
                   custom_feeds: list[dict] | None = None):
    """Run the full pipeline in a background thread, updating job status."""
    try:
        date_str = datetime.date.today().strftime("%Y-%m-%d")
        ts = datetime.datetime.now().strftime("%H%M%S")

        # --- Step 1: Fetch ---
        update_job(job_id, status="running", progress=10,
                   message="Fetching news from RSS feeds...")

        feeds = get_feeds(categories, config_path)

        # Merge any custom feeds sent from the UI
        if custom_feeds:
            for cf in custom_feeds:
                cat = cf.get("category", "custom").lower().strip() or "custom"
                feed_entry = {
                    "name": cf.get("name", "").strip() or cf.get("url", "Custom Feed"),
                    "url": cf["url"].strip(),
                }
                # Pass through auth fields if present
                if cf.get("auth_type"):
                    feed_entry["auth_type"] = cf["auth_type"]
                if cf.get("auth_value"):
                    feed_entry["auth_value"] = cf["auth_value"]
                if cf.get("auth_header"):
                    feed_entry["auth_header"] = cf["auth_header"]

                feeds.setdefault(cat, []).append(feed_entry)
            log.info(f"Added {len(custom_feeds)} custom feed(s) from UI")

        articles = fetch_rss_articles(feeds, max_articles=max_articles)

        if len(articles) < 3:
            update_job(job_id, progress=20,
                       message="Few RSS results — trying NewsAPI fallback...")
            api_articles = fetch_newsapi_articles(categories, max_articles)
            articles.extend(api_articles)
            articles = articles[:max_articles]

        if not articles:
            update_job(job_id, status="error", progress=100,
                       message="No articles found from any source.",
                       error="No articles available. Check your internet connection or RSS feed URLs.")
            return

        update_job(job_id, progress=30,
                   message=f"Found {len(articles)} articles. Enriching content...")

        # --- Step 2: Enrich ---
        articles = enrich_articles(articles)

        # Serialize articles for the frontend
        articles_serializable = []
        for a in articles:
            articles_serializable.append({
                "title": a["title"],
                "summary": a["summary"][:200] + "..." if len(a["summary"]) > 200 else a["summary"],
                "source": a["source"],
                "category": a["category"],
                "link": a["link"],
            })

        update_job(job_id, progress=45, articles=articles_serializable,
                   message="Generating podcast script...")

        # --- Step 3: Script ---
        script = generate_script(articles, date_str, podcast_name=podcast_name)

        script_path = str(OUTPUT_DIR / f"script_{date_str}_{ts}.txt")
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script)

        update_job(job_id, progress=60, script=script,
                   message="Converting script to audio (this may take a minute)...")

        # --- Step 4: TTS ---
        output_filename = f"podcast_{date_str}_{ts}.mp3"
        output_path = str(OUTPUT_DIR / output_filename)

        tts_func = TTS_ENGINES.get(tts_engine)
        if not tts_func:
            update_job(job_id, status="error", progress=100,
                       error=f"Unknown TTS engine: {tts_engine}")
            return

        extra = tts_kwargs or {}
        try:
            tts_func(script, output_path, **extra)
        except Exception as e:
            error_msg = str(e)
            log.error(f"TTS ({tts_engine}) failed: {error_msg}")

            if tts_engine != "gtts":
                update_job(job_id, progress=70,
                           message=f"{tts_engine} failed. Falling back to gTTS...\n({error_msg})")
                try:
                    from podcast_generator import tts_gtts
                    tts_gtts(script, output_path)
                except Exception as e2:
                    update_job(job_id, status="error", progress=100,
                               error=f"Both {tts_engine} and gTTS failed.\n\n"
                                     f"{tts_engine} error: {error_msg}\n\n"
                                     f"gTTS error: {e2}")
                    return
            else:
                update_job(job_id, status="error", progress=100,
                           error=f"gTTS failed: {error_msg}")
                return

        file_size_mb = os.path.getsize(output_path) / (1024 * 1024)
        word_count = len(script.split())
        est_minutes = word_count / 150

        update_job(job_id,
                   status="done",
                   progress=100,
                   message="Podcast ready!",
                   result_file=output_filename,
                   file_size=f"{file_size_mb:.1f} MB",
                   duration=f"~{est_minutes:.0f} min",
                   word_count=word_count,
                   article_count=len(articles))

    except Exception as e:
        log.exception("Pipeline error")
        update_job(job_id, status="error", progress=100,
                   error=str(e), message="An unexpected error occurred.")


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/categories")
def api_categories():
    """Return available categories and feed counts."""
    result = {}
    for cat, feeds in DEFAULT_FEEDS.items():
        result[cat] = {
            "feed_count": len(feeds),
            "feeds": [f["name"] for f in feeds],
            "label": CATEGORY_LABELS.get(cat, cat.replace("_", " ").title()),
        }
    return jsonify(result)


@app.route("/api/generate", methods=["POST"])
def api_generate():
    """Start a podcast generation job."""
    data = request.get_json(force=True) if request.is_json else {}

    categories = data.get("categories", ["world"])
    tts_engine = data.get("tts", "gtts")
    max_articles = min(int(data.get("max_articles", 10)), 25)
    podcast_name = data.get("podcast_name", "The Daily Byte")
    config_path = data.get("config_path", None)

    # Collect any API keys / TTS settings sent from the frontend
    tts_kwargs = {}
    if data.get("elevenlabs_api_key"):
        tts_kwargs["api_key"] = data["elevenlabs_api_key"]
    if data.get("elevenlabs_voice_id"):
        tts_kwargs["voice_id"] = data["elevenlabs_voice_id"]
    if data.get("elevenlabs_model"):
        tts_kwargs["model_id"] = data["elevenlabs_model"]
    if data.get("newsapi_key"):
        # Temporarily set for the pipeline thread
        os.environ["NEWSAPI_KEY"] = data["newsapi_key"]

    # Collect any custom feeds sent from the frontend
    custom_feeds = data.get("custom_feeds", [])
    # Validate: each must have at least a url
    custom_feeds = [cf for cf in custom_feeds if cf.get("url", "").strip()]

    job_id = str(uuid.uuid4())[:8]
    jobs[job_id] = {
        "id": job_id,
        "status": "queued",
        "progress": 0,
        "message": "Starting...",
        "result_file": None,
        "script": None,
        "articles": None,
        "error": None,
        "created": datetime.datetime.now().isoformat(),
    }

    thread = threading.Thread(
        target=run_generation,
        args=(job_id, categories, tts_engine, max_articles, podcast_name,
              config_path, tts_kwargs, custom_feeds or None),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id}), 202


@app.route("/api/status/<job_id>")
def api_status(job_id):
    """Poll job status."""
    job = jobs.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


@app.route("/api/audio/<filename>")
def api_audio(filename):
    """Serve a generated MP3 file."""
    safe_path = OUTPUT_DIR / filename
    if not safe_path.exists():
        abort(404)
    return send_file(str(safe_path), mimetype="audio/mpeg", as_attachment=False)


@app.route("/api/download/<filename>")
def api_download(filename):
    """Download a generated MP3 file."""
    safe_path = OUTPUT_DIR / filename
    if not safe_path.exists():
        abort(404)
    return send_file(str(safe_path), mimetype="audio/mpeg", as_attachment=True,
                     download_name=filename)


@app.route("/api/episodes")
def api_episodes():
    """List previously generated episodes."""
    episodes = []
    for f in sorted(OUTPUT_DIR.glob("podcast_*.mp3"), reverse=True):
        size_mb = f.stat().st_size / (1024 * 1024)
        # Try to find matching script
        script_name = f.name.replace("podcast_", "script_").replace(".mp3", ".txt")
        script_path = OUTPUT_DIR / script_name
        episodes.append({
            "filename": f.name,
            "size": f"{size_mb:.1f} MB",
            "date": f.stem.replace("podcast_", "").rsplit("_", 1)[0],
            "has_script": script_path.exists(),
        })
    return jsonify(episodes[:20])  # Last 20


@app.route("/api/script/<filename>")
def api_script(filename):
    """Return the text script for an episode."""
    # Derive script filename from audio filename
    script_name = filename.replace("podcast_", "script_").replace(".mp3", ".txt")
    script_path = OUTPUT_DIR / script_name
    if not script_path.exists():
        return jsonify({"error": "Script not found"}), 404
    return jsonify({"script": script_path.read_text(encoding="utf-8")})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Auto-Podcast Web Server")
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1, or HOST env var)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", 5000)),
        help="Port (default: 5000, or PORT env var)",
    )
    parser.add_argument("--debug", action="store_true", help="Enable Flask debug mode")
    args = parser.parse_args()

    print(f"\n  Auto-Podcast Server")
    print(f"  Open your browser to: http://{args.host}:{args.port}\n")

    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
