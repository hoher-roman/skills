"""Helpers for yt: find moments in a transcript, check a summary and serve the archive viewer.

Usage:
  python summary.py config [--set-output-dir <path>] [--set-language <code>] [--set-model <model>]
                           [--set-parallel <n>] [--set-port <port>]
      prints the archive folder and the summary section of the config; the options change them
  python summary.py find "<words>"
      videos, channels and playlists of the archive whose names contain all the words
  python summary.py plan <channel or playlist: link, ID, @handle or name> [--refresh]
                         [--types video,short,stream,podcast] [--since YYYY-MM-DD] [--sample-of <download plan>]
      overview of the archived videos to summarize, saved as a plan (--refresh: also videos that have a summary;
      --sample-of: the sample is the one downloaded with fetch.py download --sample)
  python summary.py status <plan> [--sample]
      which videos of the plan are summarized and which remain
  python summary.py info <video_id>
      paths of the video's archive files, the summary language and the viewer labels still to translate
  python summary.py locate <video_id> "<phrase>" ["<phrase>" ...]
      start time (seconds) of each phrase in the transcript, by word timing from the .json3
  python summary.py silences <video_id>
      stretches of the video without speech (no words, or only marks such as [Music]), for the flow
  python summary.py sentences <video_id>
      the transcript split into numbered sentences with their start, saved once as sentences.<lang>.json
  python summary.py keep <video_id>
      moves an existing summary.<lang>.json aside as summary.<lang>.<date>.json, before a new analysis
  python summary.py check <video_id>
      validates summary.<lang>.json against what the viewer expects
  python summary.py start [<video_id>] [--open]
      makes sure the viewer server runs in the background and prints its address (--open: also in the browser)
  python summary.py stop
      stops the background viewer server
  python summary.py serve
      runs the viewer server in the foreground (start uses this)

Videos are downloaded from YouTube by fetch.py next to this script (it needs yt-dlp, this script does not).

The viewer (viewer.html) lives next to this script; the archive holds only data:
summary.<lang>.json per video and summary-labels.<lang>.json (viewer labels in the summary language) in its root.

Exit codes: 0 done, 1 error, 4 output_dir not set.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from fetch import CONFIG_PATH, DEFAULT_FETCH_CONFIG

SERVER_LOG = Path.home() / ".yt-skills" / "viewer-server.log"
DEFAULT_SUMMARY_CONFIG = {"language": "en", "model": "inherit", "parallel": 3, "port": 8765}
SCRIPT = Path(__file__).resolve()
VIEWER = SCRIPT.with_name("viewer.html")
LEAD_SECONDS = 1  # start a moment slightly before the phrase so the sentence is not cut
VIDEO_ID = re.compile(r"[\w-]+")

# Viewer labels in English. summary-labels.<lang>.json in the archive root overrides them in the summary language.
LABELS = {
    "archive": "YouTube archive",
    "back": "Archive",
    "search": "Search videos",
    "search_all": "Search channels and videos",
    "channels": "Channels",
    "videos": "Videos",
    "channel_videos_one": "{n} video",
    "channel_videos_other": "{n} videos",
    "newest": "newest {date}",
    "only_summaries": "Only with a summary",
    "video_count": "Videos: {n}",
    "summary_count": "with a summary: {n}",
    "summary_badge": "Summary",
    "no_results": "No video matches.",
    "not_found": "This video is not in the archive.",
    "list_not_found": "This channel or playlist is not in the archive.",
    "playlists": "Playlists",
    "overview": "Overview",
    "topics": "Topics",
    "ideas": "Main ideas",
    "reasoning": "Reasoning",
    "moments": "In the video",
    "to_playing": "Playing now",
    "to_playing_title": "Scroll to the part being played",
    "chapters": "Chapters",
    "description": "Description",
    "no_summary": "This video has no summary yet.",
    "no_summary_command": "You can also send Claude this command:",
    "copy": "Copy",
    "copied": "Copied",
    "summarize": "Create summary",
    "summarize_channel": "Create missing summaries ({n})",
    "summarize_confirm": "Create the missing summaries? Videos: {n}, total length {time}, model {model}. "
                         "It runs in the background on your Claude account.",
    "job_queued": "Waiting in the queue…",
    "job_running": "Creating the summary… This usually takes 1–3 minutes.",
    "job_error": "The summary could not be created: {error}",
    "jobs_active": "Summaries in progress: {n}",
    "badge_working": "In progress",
    "settings": "Settings",
    "settings_appearance": "Appearance",
    "settings_ui_language": "Page language",
    "settings_ui_language_note": "Changes at once. Summaries stay in the summary language.",
    "settings_theme": "Theme",
    "settings_theme_note": "Remembered in this browser only.",
    "settings_file": "Saved in {path}",
    "settings_summary": "Summaries",
    "settings_language": "Summary language",
    "settings_language_note": "ISO code such as en, de or sk. The pages show summaries in this language; "
                              "/yt translates the page labels for a new language.",
    "settings_model": "Model for summaries",
    "settings_model_inherit": "Claude Code default",
    "settings_parallel": "Summaries at once",
    "settings_server": "Server",
    "settings_port": "Port",
    "settings_port_note": "After saving, the server moves to the new port and this page follows it.",
    "settings_archive": "Archive",
    "settings_output_dir": "Archive folder",
    "settings_output_dir_note": "An existing folder. Nothing is moved; the pages then show the archive in that folder.",
    "settings_fallback": "Caption languages when the video language is unknown",
    "settings_fallback_note": "ISO codes separated by commas, in order of preference.",
    "settings_explorer_names": "Readable folder names in Explorer",
    "settings_save": "Save",
    "settings_saved": "Saved.",
    "settings_unchanged": "Nothing changed.",
    "settings_moving": "Moving the server to port {port}…",
    "settings_move_failed": "The server does not answer on port {port}. Run open-archive.cmd in the skill folder.",
    "settings_bad_language": "Enter language codes such as en or sk.",
    "settings_bad_model": "Enter a valid model name.",
    "settings_bad_parallel": "Enter a number from 1 to 10.",
    "settings_bad_port": "Enter a port from 1024 to 65535.",
    "settings_port_taken": "Another program uses this port.",
    "settings_bad_dir": "This folder does not exist.",
    "settings_busy": "Summaries are being created; change this when they are done.",
    "settings_error": "Saving failed: {error}",
    "flow": "Flow of the video",
    "flow_curve": "Curve",
    "flow_strip": "Strip",
    "flow_missing": "This summary has no flow yet.",
    "flow_create": "Create flow",
    "flow_create_list": "Add missing flows ({n})",
    "flow_confirm": "Add the flow to the summaries that have none? Videos: {n}, total length {time}, model {model}. "
                    "It runs in the background on your Claude account; the summaries themselves stay as they are.",
    "flow_job_queued": "The flow is waiting in the queue…",
    "flow_job_running": "Creating the flow… This usually takes about a minute.",
    "flow_job_error": "The flow could not be created: {error}",
    "flow_seek": "Play from {time}",
    "flow_kind_silence": "Silence",
    "flow_kind_promo": "Ad, promotion",
    "flow_kind_smalltalk": "Small talk",
    "flow_kind_tangent": "Digression",
    "flow_kind_frame": "Framing, transition",
    "flow_kind_context": "Context",
    "flow_kind_loose": "Content: loose",
    "flow_kind_solid": "Content: solid",
    "flow_kind_dense": "Content: dense",
    "flow_ideas": "Main idea",
    "highlight": "Important",
    "add": "Add videos",
    "add_title": "Add videos to the archive",
    "add_hint": "Links to videos, playlists or channels, one per line, or words to search YouTube for",
    "add_placeholder": "https://www.youtube.com/@channel\nor: Karpathy tokenizer",
    "add_note": "Nothing is downloaded before you confirm the overview. Ctrl+Enter continues.",
    "add_next": "Continue",
    "add_back": "Back",
    "add_close": "Close",
    "add_searching": "Searching YouTube…",
    "add_surveying": "Finding out what the link holds…",
    "add_error": "Failed: {error}",
    "add_results": "Found on YouTube: {query}",
    "add_no_results": "YouTube found nothing for: {query}",
    "add_in_archive": "In the archive",
    "add_live": "Live or upcoming",
    "add_views": "{n} views",
    "add_selected": "Add selected ({n})",
    "add_picked_title": "Selected videos ({n})",
    "add_kind_video": "Video",
    "add_kind_channel": "Channel",
    "add_kind_playlist": "Playlist",
    "add_type_video": "Videos",
    "add_type_short": "Shorts",
    "add_type_stream": "Streams",
    "add_type_podcast": "Podcasts",
    "add_type_unknown": "Unknown type",
    "add_skipped": "skipped",
    "add_col_count": "Count",
    "add_col_time": "Length",
    "add_total": "Total",
    "add_since": "Published since",
    "add_refilter": "Update overview",
    "add_known": "Already in the archive, skipped: {n}",
    "add_unavailable": "Unavailable (private or deleted): {n}",
    "add_no_duration": "\"+\" and \"?\": YouTube gives no length for some videos (mostly shorts).",
    "add_since_note": "The publish date is checked only when downloading, so the counts are an upper bound.",
    "add_estimate": "Estimated time: about {n} min",
    "add_nothing": "Nothing new to download.",
    "add_sample": "Sample ({n} most viewed)",
    "add_download_all": "Download all ({n})",
    "add_download_sample": "Sample only ({n})",
    "add_download_video": "Download",
    "add_check_video": "Check for changes",
    "add_whole_playlist": "The whole playlist instead",
    "add_video_in_archive": "Already in the archive; downloading again checks it for changes.",
    "add_video_not_yet": "Cannot be downloaded yet (premiere or live stream in progress).",
    "add_transcript": "Transcript: {language}, {kind}",
    "add_captions_manual": "manual captions",
    "add_captions_auto": "automatic captions",
    "add_no_transcript": "No transcript: only the description and details are saved.",
    "add_target": "Saved to {path}",
    "add_summarize": "Then create summaries",
    "add_summarize_note": "For the new videos with a transcript, on your Claude account (model {model}).",
    "add_started": "Added to the downloads.",
    "add_downloads": "Downloads",
    "add_dl_queued": "Waiting…",
    "add_dl_starting": "Downloading…",
    "add_dl_running": "Downloading {done}/{total}",
    "add_dl_done_one": "Done, {n} new video",
    "add_dl_done_other": "Done, {n} new videos",
    "add_dl_summaries": "summaries queued: {n}",
    "add_dl_error": "Stopped: {error}",
    "regen": "Regenerate",
    "regen_hint": "Create the whole summary again (model {model}); the current version is kept.",
    "regen_more": "Regenerate with choices",
    "regen_title": "Regenerate the summary",
    "regen_what": "What to create again",
    "regen_summary": "The whole summary",
    "regen_summary_note": "Overview, topics, main ideas and flow.",
    "regen_flow": "Only the flow",
    "regen_flow_note": "The overview, topics and ideas stay; the important ideas are chosen again.",
    "statements": "Statements",
    "statements_missing": "This summary has no list of statements yet: every sentence of the video, grouped into thoughts.",
    "statements_create": "Create statements",
    "statements_create_list": "Add missing statements ({n})",
    "statements_confirm": "Add the list of statements to the summaries that have none? Videos: {n}, total length {time}, model {model}. It runs in the background on your Claude account; the summaries themselves stay as they are.",
    "statements_job_queued": "The statements are waiting in the queue…",
    "statements_job_running": "Creating the statements… This takes a few minutes.",
    "statements_job_error": "The statements could not be created: {error}",
    "st_filler": "Filler",
    "st_type": "Kind of sentence",
    "st_support": "Support",
    "st_value": "Value",
    "st_relation": "Relation",
    "st_type_claim": "Claim",
    "st_type_fact": "Fact",
    "st_type_definition": "Definition",
    "st_type_explanation": "Explanation",
    "st_type_example": "Example",
    "st_type_advice": "Advice",
    "st_type_warning": "Warning",
    "st_type_opinion": "Opinion",
    "st_type_prediction": "Prediction",
    "st_type_question": "Question",
    "st_support_none": "Unsupported",
    "st_support_reasoning": "Reasoning",
    "st_support_experience": "Experience",
    "st_support_example": "Example",
    "st_support_data": "Data",
    "st_support_demo": "Demo",
    "st_support_source": "Source",
    "st_value_known": "Known",
    "st_value_useful": "Useful",
    "st_value_insight": "Insight",
    "st_rel_repeats": "Repeats",
    "st_rel_refines": "Refines",
    "st_rel_contradicts": "Contradicts",
    "st_rel_answers": "Answers",
    "st_hide_filler": "Hide filler",
    "st_filters": "Filters",
    "st_ctrl_hint": "Ctrl+click on a sentence plays the video from it; Shift+click marks it.",
    "st_marked": "Marked",
    "st_marks_error": "The marks could not be saved: {error}",
    "st_search": "Search the sentences and terms",
    "st_clear": "Clear filters",
    "st_count": "{shown} of {total} sentences",
    "st_thought": "Thought",
    "st_idea": "Main idea {n}",
    "st_nothing": "No sentence matches the filters.",
    "context": "About the video",
    "context_people": "People",
    "context_event": "Event",
    "context_format": "Format",
    "context_tools": "Tools",
    "context_role_host": "host",
    "context_role_guest": "guest",
    "context_role_speaker": "speaker",
    "context_role_panelist": "panelist",
    "context_format_talk": "Talk by one speaker",
    "context_format_interview": "Interview",
    "context_format_panel": "Panel discussion",
    "context_format_discussion": "Discussion",
    "context_format_tutorial": "Tutorial",
    "context_format_demo": "Demo",
    "context_format_stream": "Live stream",
    "context_qa": "Audience questions from {time}",
    "context_tool_kind_tool": "Tool",
    "context_tool_kind_plugin": "Plugin or extension",
    "context_tool_kind_service": "Service",
    "context_tool_kind_model": "Model",
    "context_tool_kind_library": "Library",
    "context_tool_hint": "Show the statements about {name}",
    "context_missing": "No details about the video yet: the people, the event, the format and the tools.",
    "context_create": "Find the details",
    "context_create_list": "Add missing details ({n})",
    "context_confirm": "Find the people, event, format and tools for the summaries that have none? Videos: {n}, total length {time}, model {model}. It runs in the background on your Claude account; the summaries themselves stay as they are.",
    "context_job_queued": "The details are waiting in the queue…",
    "context_job_running": "Finding the details… This usually takes a minute or two.",
    "context_job_error": "The details could not be found: {error}",
    "regen_context": "Only the details",
    "regen_context_note": "The people, the event, the format and the tools; the rest of the summary stays.",
    "regen_statements": "Only the statements",
    "regen_statements_note": "Every sentence with its kind, grouped into thoughts; the rest of the summary stays.",
    "regen_model": "Model for this run",
    "regen_model_default": "As in the settings ({model})",
    "regen_note": "Note for Claude",
    "regen_note_placeholder": "e.g. focus on the practical advice, skip the sponsor reads",
    "regen_note_hint": "Saved with the summary and offered again next time.",
    "regen_kept": "The current version is kept as a dated copy next to the summary.",
    "regen_cancel": "Cancel",
    "regen_start": "Regenerate",
    "regen_note_shown": "note: {note}",
    "version": "Version",
    "version_current": "Current · {date}",
    "version_old": "Older · {date}",
    "version_notice": "An older version of the summary, from {date}.",
    "version_show_current": "Show the current version",
    "theme_auto": "Auto",
    "theme_light": "Light",
    "theme_dark": "Dark",
    "open_youtube": "Open on YouTube",
    "player_fallback": "The video cannot be played on this page. Times open it on YouTube in a new tab.",
}


class Fail(Exception):
    pass


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_config():
    stored = read_json(CONFIG_PATH, {}) or {}
    return {**DEFAULT_SUMMARY_CONFIG, **(stored.get("summary") or {}), "output_dir": stored.get("output_dir")}


def save_config(stored):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, CONFIG_PATH)


LANGUAGE_CODE = re.compile(r"[a-z]{2,3}(-[a-z0-9]{2,8})*")
MODELS = ("inherit", "opus", "sonnet", "haiku")
MODEL_NAME = re.compile(r"[\w.\-\[\]]{1,60}")
NOTE_LIMIT = 1000  # characters of the note given to one summary


def ui_languages(config):
    """Languages the viewer pages can be shown in: English (built in) and each translated labels file."""
    found = {"en"}
    if config.get("output_dir"):
        root = Path(config["output_dir"]).expanduser()
        found |= {f.name[len("summary-labels."):-len(".json")] for f in root.glob("summary-labels.*.json")}
    return sorted(code for code in found if LANGUAGE_CODE.fullmatch(code))


def ui_language(config):
    """The language of the viewer pages: the chosen one, else the summary language."""
    return config.get("ui_language") or config["language"]


def page_labels(root, config):
    language = ui_language(config)
    translated = {} if language == "en" else read_json(labels_file(root, language), {}) or {}
    return language, {**LABELS, **translated}


def settings_payload():
    """What the settings menu of the viewer shows: the whole shared config with defaults filled in."""
    stored = read_json(CONFIG_PATH, {}) or {}
    return {"config": str(CONFIG_PATH), "output_dir": stored.get("output_dir"),
            "fetch": {**DEFAULT_FETCH_CONFIG, **(stored.get("fetch") or {})},
            "summary": {**DEFAULT_SUMMARY_CONFIG, **(stored.get("summary") or {})},
            "ui_language": ui_language(load_config()), "ui_languages": ui_languages(load_config()),
            "models": list(MODELS), "windows": os.name == "nt", "busy": JOBS.busy()}


def port_free(port):
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def int_or_zero(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def apply_settings(body):
    """Check and save settings changed in the viewer.

    Returns (changed keys with their new values, None), or (None, (field, error label)) when a value is wrong;
    then nothing is saved."""
    stored = read_json(CONFIG_PATH, {}) or {}
    summary = {**DEFAULT_SUMMARY_CONFIG, **(stored.get("summary") or {})}
    fetch = {**DEFAULT_FETCH_CONFIG, **(stored.get("fetch") or {})}
    changes = {}
    new = body.get("summary") or {}
    if "language" in new:
        language = str(new["language"]).strip().lower()
        if not LANGUAGE_CODE.fullmatch(language):
            return None, ("summary.language", "settings_bad_language")
        changes["summary.language"] = language
    if "ui_language" in new:
        language = str(new["ui_language"]).strip().lower()
        if language not in ui_languages(load_config()):
            return None, ("summary.ui_language", "settings_bad_language")
        changes["summary.ui_language"] = language
    if "model" in new:
        model = str(new["model"]).strip().lower()
        if not MODEL_NAME.fullmatch(model):
            return None, ("summary.model", "settings_bad_model")
        changes["summary.model"] = model
    if "parallel" in new:
        parallel = int_or_zero(new["parallel"])
        if not 1 <= parallel <= 10:
            return None, ("summary.parallel", "settings_bad_parallel")
        changes["summary.parallel"] = parallel
    if "port" in new:
        port = int_or_zero(new["port"])
        if not 1024 <= port <= 65535:
            return None, ("summary.port", "settings_bad_port")
        if port != summary["port"]:
            if JOBS.busy():
                return None, ("summary.port", "settings_busy")
            if not port_free(port):
                return None, ("summary.port", "settings_port_taken")
            changes["summary.port"] = port
    new = body.get("fetch") or {}
    if "caption_fallback_languages" in new:
        value = new["caption_fallback_languages"]
        codes = [str(c).strip().lower() for c in (value.split(",") if isinstance(value, str) else value or [])]
        codes = [c for c in codes if c]
        if not all(LANGUAGE_CODE.fullmatch(c) for c in codes):
            return None, ("fetch.caption_fallback_languages", "settings_bad_language")
        changes["fetch.caption_fallback_languages"] = codes
    if "explorer_names" in new:
        changes["fetch.explorer_names"] = bool(new["explorer_names"])
    if "output_dir" in body:
        text = str(body["output_dir"] or "").strip()
        path = Path(text).expanduser()
        if not text or not path.is_absolute() or not path.is_dir():
            return None, ("output_dir", "settings_bad_dir")
        old = stored.get("output_dir")
        if not old or path.resolve() != Path(old).expanduser().resolve():
            if JOBS.busy():
                return None, ("output_dir", "settings_busy")
            changes["output_dir"] = path.resolve().as_posix()
    # Save only real changes; values left as they were stay as they are in the file (or absent, as defaults).
    current = {"output_dir": stored.get("output_dir"), **{f"summary.{k}": v for k, v in summary.items()},
               **{f"fetch.{k}": v for k, v in fetch.items()}}
    changes = {key: value for key, value in changes.items() if current.get(key) != value}
    for key, value in changes.items():
        if "." in key:
            section, name = key.split(".", 1)
            stored.setdefault(section, {})[name] = value
        else:
            stored[key] = value
    if changes:
        save_config(stored)
    return changes, None


def archive_root(config):
    if not config.get("output_dir"):
        print(f"output_dir is not set in {CONFIG_PATH}. Run: summary.py config --set-output-dir PATH")
        sys.exit(4)
    return Path(config["output_dir"]).expanduser()


def video_folder(root, video_id):
    if VIDEO_ID.fullmatch(video_id):
        for folder in root.glob(f"channels/*/{video_id}"):
            if (folder / "info.json").exists():
                return folder
    raise Fail(f"video {video_id} is not in the archive {root}")


def transcript_file(folder):
    info = read_json(folder / "info.json", {}) or {}
    transcript = (info.get("fetch") or {}).get("transcript")
    if not transcript:
        raise Fail("the video has no transcript")
    return folder / f"transcript.{transcript['language']}.json3", transcript


def labels_file(root, language):
    return root / f"summary-labels.{language}.json"


def hms(seconds):
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def seconds_of(value):
    """Accept 754, "754", "12:34" or "1:02:03"."""
    if isinstance(value, (int, float)):
        return int(value)
    total = 0
    for part in str(value).split(":"):
        total = total * 60 + int(part)
    return total


# ---------- locate ----------

def normalize(word):
    return re.sub(r"[^\w]", "", word.lower())


def timed_words(json3_path):
    """[(seconds, normalized word)] for every word of the transcript."""
    data = read_json(json3_path, {}) or {}
    words = []
    for event in data.get("events", []):
        base = event.get("tStartMs", 0)
        for seg in event.get("segs") or []:
            at = (base + seg.get("tOffsetMs", 0)) / 1000
            for word in seg.get("utf8", "").replace(">>", " ").split():
                if token := normalize(word):
                    words.append((at, token))
    return words


def locate(words, phrase):
    """All start times where the phrase's words appear in a row."""
    wanted = [t for t in (normalize(w) for w in phrase.split()) if t]
    if not wanted:
        return []
    tokens = [w for _, w in words]
    hits = []
    for i in range(len(tokens) - len(wanted) + 1):
        if tokens[i:i + len(wanted)] == wanted:
            hits.append(max(0, int(words[i][0]) - LEAD_SECONDS))
    return hits


# ---------- silences ----------

SILENCE_SECONDS = 15  # a stretch without speech at least this long is a silence segment of the flow
NON_SPEECH = re.compile(r"\[[^\]]*\]|\([^)]*\)|[♪♫\s]+")  # [Music], [Applause], (laughs), music notes
WORD_SECONDS = 2.5  # longest a single timed word is taken to last


def speech_spans(json3_path):
    """[(start, end)] in seconds of everything said in the transcript.

    Automatic captions time every word (several segments per event): a word lasts until the next one, at most
    WORD_SECONDS. Manual captions have one segment per line: the line lasts as long as it is shown."""
    data = read_json(json3_path, {}) or {}
    spans = []
    for event in data.get("events", []):
        base, shown = event.get("tStartMs", 0), event.get("dDurationMs", 0)
        segs = [seg for seg in event.get("segs") or [] if seg.get("utf8", "").strip()]
        timed = len(segs) > 1
        for i, seg in enumerate(segs):
            if NON_SPEECH.fullmatch(seg["utf8"].strip()):
                continue
            start = base + seg.get("tOffsetMs", 0)
            end = base + segs[i + 1].get("tOffsetMs", 0) if i + 1 < len(segs) else base + shown
            if timed:
                end = min(end, start + WORD_SECONDS * 1000)
            spans.append((start / 1000, max(end, start) / 1000))
    return sorted(spans)


def silences(json3_path, duration, minimum=SILENCE_SECONDS):
    """[(start, end)] in whole seconds of the stretches without speech that last at least `minimum` seconds."""
    found, said_until = [], 0.0
    for start, end in speech_spans(json3_path) + [(duration, duration)]:
        if start - said_until >= minimum:
            found.append((int(said_until), int(start)))
        said_until = max(said_until, end)
    return found


# ---------- sentences ----------

SENTENCE_END = re.compile(r"[.?!…][\"'”’)\]]*$")
ABBREVIATIONS = {"mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "jr.", "sr.", "vs.", "etc.", "e.g.", "i.e.", "inc.",
                 "no.", "approx.", "cf.", "fig."}
SENTENCE_PAUSE = 1.0  # without punctuation: a pause this long (seconds) ends a sentence
SENTENCE_WORDS = 25   # without punctuation: at most this many words in one


def spoken_words(json3_path):
    """[(seconds, word)] of the transcript as written; None for a change of speaker (">>")."""
    data = read_json(json3_path, {}) or {}
    words = []
    for event in data.get("events", []):
        base = event.get("tStartMs", 0)
        for seg in event.get("segs") or []:
            at = (base + seg.get("tOffsetMs", 0)) / 1000
            for word in seg.get("utf8", "").replace(">>", " >> ").split():
                words.append((at, None) if word == ">>" else (at, word))
    return words


def split_sentences(json3_path):
    """The transcript as sentences [{"start": seconds, "text"}]. With punctuation a sentence ends at . ? ! before
    a capital letter, a digit or a pause (not after an abbreviation); without it at a pause or after
    SENTENCE_WORDS words. A change of speaker always ends one."""
    words = spoken_words(json3_path)
    said = [w for _, w in words if w]
    punctuated = sum(1 for w in said if SENTENCE_END.search(w)) * 40 >= max(1, len(said))
    sentences, current = [], []

    def close():
        if current:
            sentences.append({"start": round(current[0][0], 1), "text": " ".join(w for _, w in current)})
            current.clear()

    for i, (at, word) in enumerate(words):
        if word is None:
            close()
            continue
        current.append((at, word))
        following = next(((t, w) for t, w in words[i + 1:] if w), None)
        if following is None:
            continue
        pause = following[0] - at
        if punctuated:
            ends = (SENTENCE_END.search(word) and word.lower() not in ABBREVIATIONS
                    and (following[1][0].isupper() or following[1][0].isdigit() or following[1][0] in "\"“'‘[("
                         or pause >= 1.5))
        else:
            ends = (pause >= SENTENCE_PAUSE and len(current) >= 4) or len(current) >= SENTENCE_WORDS
        if ends:
            close()
    close()
    return sentences


def sentences_file(folder):
    raw, _ = transcript_file(folder)
    return raw.with_name(raw.name.replace("transcript.", "sentences.").replace(".json3", ".json"))


def load_sentences(folder, create=False):
    """The numbered sentences of the video (saved once, so their numbers stay), or None."""
    try:
        path = sentences_file(folder)
    except Fail:
        return None
    data = read_json(path, None) if path.exists() else None
    if isinstance(data, dict) and isinstance(data.get("sentences"), list):
        return data["sentences"]
    if not create:
        return None
    raw, _ = transcript_file(folder)
    found = split_sentences(raw)
    path.write_text(json.dumps({"source": raw.name, "sentences": found}, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    return found


# ---------- check ----------

# The kinds of talk in a summary's flow and their level: below 0 nothing on the video's subject, 0 framing,
# above 0 the subject, by how much the listener learns (ANALYSIS.md).
FLOW_KINDS = {"silence": -4, "promo": -3, "smalltalk": -2, "tangent": -1, "frame": 0,
              "context": 1, "loose": 2, "solid": 3, "dense": 4}
MAX_HIGHLIGHTS = 3


def flow_problems(flow, duration):
    """What is wrong with a summary's flow (consecutive segments over the whole video)."""
    if not isinstance(flow, list) or not flow:
        return ["flow is not a list of segments"]
    problems, previous = [], -1
    for number, segment in enumerate(flow, 1):
        where = f"flow[{number}]"
        if not isinstance(segment, dict):
            problems.append(f"{where}: not an object")
            continue
        if segment.get("kind") not in FLOW_KINDS:
            problems.append(f"{where}: kind {segment.get('kind')!r} is not one of {', '.join(FLOW_KINDS)}")
        if not str(segment.get("label") or "").strip():
            problems.append(f"{where}: missing label")
        try:
            at = seconds_of(segment.get("start"))
        except (TypeError, ValueError):
            problems.append(f"{where}: start {segment.get('start')!r} is not seconds or m:ss")
            continue
        if number == 1 and at != 0:
            problems.append(f"{where}: the first segment must start at 0:00, not {hms(at)}")
        elif at <= previous:
            problems.append(f"{where}: start {hms(at)} is not after the previous segment ({hms(previous)})")
        if duration and at >= duration:
            problems.append(f"{where}: start {hms(at)} is at or after the end of the video ({hms(duration)})")
        previous = at
    return problems


# The statements of a summary: a kind for each sentence (empty: filler), thoughts over runs of content sentences.
SENTENCE_TYPES = ("claim", "fact", "definition", "explanation", "example", "advice", "warning", "opinion",
                  "prediction", "question")
THOUGHT_SUPPORT = ("none", "reasoning", "experience", "example", "data", "demo", "source")
THOUGHT_VALUE = ("known", "useful", "insight")
THOUGHT_RELATIONS = ("repeats", "refines", "contradicts", "answers")


def statements_problems(statements, sentence_count, idea_count):
    """What is wrong with the statements of a summary, against the number of sentences of the video."""
    if not isinstance(statements, dict):
        return ["statements is not an object"]
    if sentence_count is None:
        return ["statements: the video has no sentences file; run summary.py sentences first"]
    problems = []
    if statements.get("sentences") != sentence_count:
        problems.append(f"statements.sentences is {statements.get('sentences')!r}, the video has {sentence_count}")
    types = statements.get("types")
    if not isinstance(types, list) or len(types) != sentence_count:
        return problems + [f"statements.types must list one kind for each of the {sentence_count} sentences "
                           f"(has {len(types) if isinstance(types, list) else 'none'})"]
    for number, kind in enumerate(types, 1):
        if kind not in SENTENCE_TYPES and kind != "":
            problems.append(f"sentence {number}: kind {kind!r} is not one of {', '.join(SENTENCE_TYPES)} or \"\"")
    thoughts = statements.get("thoughts")
    if not isinstance(thoughts, list) or not thoughts:
        return problems + ["statements.thoughts is missing or empty"]
    covered, last = set(), 0
    for number, thought in enumerate(thoughts, 1):
        where = f"thought #{number}"
        if not isinstance(thought, dict):
            problems.append(f"{where}: not an object")
            continue
        first, end = thought.get("from"), thought.get("to")
        if not (isinstance(first, int) and isinstance(end, int) and 1 <= first <= end <= sentence_count):
            problems.append(f"{where}: from and to must be sentence numbers 1–{sentence_count}, from ≤ to")
        else:
            if first <= last:
                problems.append(f"{where}: starts at sentence {first}, inside or before the previous thought (to {last})")
            if not types[first - 1] or not types[end - 1]:
                problems.append(f"{where}: starts or ends with a filler sentence (no kind); "
                                "filler may only be in its middle")
            covered.update(range(first, end + 1))
            last = max(last, end)
        if not str(thought.get("text") or "").strip():
            problems.append(f"{where}: missing text")
        if thought.get("support") not in THOUGHT_SUPPORT:
            problems.append(f"{where}: support {thought.get('support')!r} is not one of {', '.join(THOUGHT_SUPPORT)}")
        if thought.get("value") not in THOUGHT_VALUE:
            problems.append(f"{where}: value {thought.get('value')!r} is not one of {', '.join(THOUGHT_VALUE)}")
        relation = thought.get("relation")
        if relation is not None and not (isinstance(relation, dict) and relation.get("kind") in THOUGHT_RELATIONS
                                         and isinstance(relation.get("to"), int) and 1 <= relation["to"] < number):
            problems.append(f"{where}: relation must be {{\"to\": an earlier thought, \"kind\": "
                            f"{' | '.join(THOUGHT_RELATIONS)}}}")
        idea = thought.get("idea")
        if idea is not None and not (isinstance(idea, int) and 1 <= idea <= idea_count):
            problems.append(f"{where}: idea {idea!r} is not a main idea (1–{idea_count})")
        terms = thought.get("terms", [])
        if not isinstance(terms, list) or not all(isinstance(t, str) and t.strip() for t in terms):
            problems.append(f"{where}: terms must be a list of words")
    loose = [n for n in range(1, sentence_count + 1) if types[n - 1] and n not in covered]
    if loose:
        problems.append(f"sentences {', '.join(map(str, loose[:8]))}{'…' if len(loose) > 8 else ''} have a kind "
                        "but are in no thought")
    return problems


# The context of a summary: who speaks, at what event, in what format, about which tools.
PERSON_ROLES = ("host", "guest", "speaker", "panelist")
FORMAT_KINDS = ("talk", "interview", "panel", "discussion", "tutorial", "demo", "stream")
TOOL_KINDS = ("tool", "plugin", "service", "model", "library")


def context_problems(context, duration):
    """What is wrong with the context of a summary."""
    if not isinstance(context, dict):
        return ["context is not an object"]
    problems = []
    people = context.get("people")
    if not isinstance(people, list):
        problems.append("context.people must be a list ([] when nobody is named)")
    else:
        hosts_done = False
        for number, person in enumerate(people, 1):
            where = f"context.people[{number}]"
            if not isinstance(person, dict) or not str(person.get("name") or "").strip():
                problems.append(f"{where}: missing name")
                continue
            if person.get("role") not in PERSON_ROLES:
                problems.append(f"{where}: role {person.get('role')!r} is not one of {', '.join(PERSON_ROLES)}")
            if person.get("role") == "host" and hosts_done:
                problems.append(f"{where}: hosts come first, before the other people")
            hosts_done = hosts_done or person.get("role") != "host"
            for field in ("title", "org"):
                if field in person and not isinstance(person[field], str):
                    problems.append(f"{where}: {field} must be text")
    event = context.get("event")
    if event is not None and not (isinstance(event, dict) and str(event.get("name") or "").strip()):
        problems.append("context.event must be {\"name\": ..., \"place\": ...} or null")
    fmt = context.get("format")
    if not isinstance(fmt, dict) or fmt.get("kind") not in FORMAT_KINDS:
        problems.append(f"context.format.kind must be one of {', '.join(FORMAT_KINDS)}")
    elif fmt.get("qa") is not None:
        try:
            at = seconds_of(fmt["qa"])
            if at < 0 or (duration and at > duration):
                problems.append(f"context.format.qa {hms(at)} is outside the video")
        except (TypeError, ValueError):
            problems.append(f"context.format.qa {fmt['qa']!r} is not seconds or m:ss")
    tools = context.get("tools")
    if not isinstance(tools, list):
        problems.append("context.tools must be a list ([] when none)")
    else:
        for number, tool in enumerate(tools, 1):
            where = f"context.tools[{number}]"
            if not isinstance(tool, dict) or not str(tool.get("name") or "").strip():
                problems.append(f"{where}: missing name")
                continue
            if tool.get("kind") not in TOOL_KINDS:
                problems.append(f"{where}: kind {tool.get('kind')!r} is not one of {', '.join(TOOL_KINDS)}")
            if "note" in tool and not isinstance(tool["note"], str):
                problems.append(f"{where}: note must be text")
    return problems


def summary_problems(summary, duration, sentence_count=None):
    """What in summary.json the viewer could not show, as readable sentences."""
    problems = []

    def time_ok(value, where):
        try:
            at = seconds_of(value)
        except (TypeError, ValueError):
            problems.append(f"{where}: start {value!r} is not seconds or m:ss")
            return
        if at < 0 or (duration and at > duration):
            problems.append(f"{where}: start {hms(at)} is outside the video (0:00–{hms(duration)})")

    if not str(summary.get("overview") or "").strip():
        problems.append("overview is empty")
    for name, fields in (("topics", ("start", "title")), ("ideas", ("start", "title", "summary"))):
        items = summary.get(name)
        if not isinstance(items, list) or not items:
            problems.append(f"{name} is missing or empty")
            continue
        for number, item in enumerate(items, 1):
            where = f"{name}[{number}]"
            missing = [f for f in fields if not item.get(f) and item.get(f) != 0]
            if missing:
                problems.append(f"{where}: missing {', '.join(missing)}")
            if "start" in item:
                time_ok(item["start"], where)
            for m_number, moment in enumerate(item.get("moments") or [], 1):
                if not moment.get("text"):
                    problems.append(f"{where}.moments[{m_number}]: missing text")
                time_ok(moment.get("start"), f"{where}.moments[{m_number}]")
    if "flow" in summary:  # summaries made before the flow existed have none
        problems += flow_problems(summary["flow"], duration)
    ideas = summary.get("ideas") if isinstance(summary.get("ideas"), list) else []
    if "statements" in summary:  # added on request
        problems += statements_problems(summary["statements"], sentence_count, len(ideas))
    if "context" in summary:  # summaries made before the context existed have none
        problems += context_problems(summary["context"], duration)
    highlighted = [i for i, idea in enumerate(ideas, 1) if isinstance(idea, dict) and "highlight" in idea]
    if len(highlighted) > MAX_HIGHLIGHTS:
        problems.append(f"{len(highlighted)} ideas have a highlight; at most {MAX_HIGHLIGHTS} may have one")
    for number in highlighted:
        if not str(ideas[number - 1]["highlight"] or "").strip():
            problems.append(f"ideas[{number}]: highlight is empty")
    return problems


# ---------- viewer server ----------

def list_videos(root, language):
    """Every video of the archive (from fetch.py's index.csv), with whether it has a summary."""
    try:
        with (root / "index.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    except OSError:
        return []
    def parts(path):
        summary = read_json(path, None) if path.exists() else None
        return summary if isinstance(summary, dict) else {}

    videos = []
    for row in rows:
        summary = parts(root / row["path"] / f"summary.{language}.json")
        videos.append({
        "id": row["video_id"],
        "channel_id": row["channel_id"],
        "channel": row["channel"],
        "title": row["title"],
        "upload_date": row["upload_date"],
        "duration": int(row["duration"] or 0),
        "type": row["type"],
        "transcript": row["transcript"],
        "summary": bool(summary),
        "flow": bool(summary.get("flow")),
        "statements": bool(summary.get("statements")),
        "context": bool(summary.get("context")),
        })
    return videos


def list_playlists(root):
    """Archived playlists with their videos in playlist order."""
    playlists = []
    for path in sorted(root.glob("playlists/*/playlist.json")):
        meta = read_json(path, {}) or {}
        playlists.append({
            "id": meta.get("id") or path.parent.name,
            "title": meta.get("title") or path.parent.name,
            "channel": meta.get("channel"),
            "checked_at": meta.get("checked_at"),
            "videos": [v["id"] for v in meta.get("videos", []) if v.get("id")],
        })
    return playlists


def list_channels(root):
    return [read_json(path, {}) or {} for path in sorted(root.glob("channels/*/channel.json"))]


# ---------- find and plan ----------

def plain(text):
    """Lowercase without diacritics, so "cafe" finds "Café"."""
    import unicodedata
    decomposed = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def matches(words, *texts):
    haystack = plain(" ".join(t or "" for t in texts))
    return all(w in haystack for w in words)


def resolve_list(root, target):
    """A channel or playlist of the archive from a link, ID, @handle or name: (kind, id, title, checked_at)."""
    channels, playlists = list_channels(root), list_playlists(root)
    parsed = urllib.parse.urlsplit(target if "://" in target else "https://" + target) if "/" in target else None
    if parsed:
        query = urllib.parse.parse_qs(parsed.query)
        if query.get("list"):
            target = query["list"][0]
        elif match := re.search(r"/channel/(UC[\w-]+)", parsed.path):
            target = match[1]
        elif match := re.search(r"/(@[\w.-]+)", parsed.path):
            target = match[1]
        elif match := re.search(r"/(?:c|user)/([^/]+)", parsed.path):
            target = urllib.parse.unquote(match[1])

    for c in channels:
        if target in (c.get("id"), c.get("handle")) or plain(target) == plain(c.get("handle")):
            return "channel", c["id"], c.get("title") or c["id"], c.get("checked_at")
    for p in playlists:
        if target == p["id"]:
            return "playlist", p["id"], p["title"], p["checked_at"]

    words = plain(target).split()
    found = [("channel", c["id"], c.get("title") or c["id"], c.get("checked_at"))
             for c in channels if matches(words, c.get("title"), c.get("handle"))]
    found += [("playlist", p["id"], p["title"], p["checked_at"]) for p in playlists if matches(words, p["title"])]
    if len(found) == 1:
        return found[0]
    if found:
        raise Fail("several channels or playlists match: "
                   + "; ".join(f"{kind} {title} ({id_})" for kind, id_, title, _ in found))
    raise Fail(f"no channel or playlist of the archive matches {target!r}")


def list_page(port, kind, list_id):
    return f"http://127.0.0.1:{port}/{'c' if kind == 'channel' else 'p'}/{list_id}"


VERSION = re.compile(r"\d{4}-\d{2}-\d{2}(?:-\d+)?")


def summary_versions(folder, language):
    """The kept older summaries (summary.<lang>.<date>.json), newest first: [{"version", "created_at", "note"}]."""
    versions = []
    for path in folder.glob(f"summary.{language}.*.json"):
        stamp = path.name[len(f"summary.{language}."):-len(".json")]
        if not VERSION.fullmatch(stamp):
            continue
        data = read_json(path, {}) or {}
        if isinstance(data, dict):
            versions.append({"version": stamp, "created_at": str(data.get("created_at") or ""),
                             "note": data.get("note") or None})
    number = lambda v: int(v["version"][11:] or 1)
    return sorted(versions, key=lambda v: (v["created_at"], v["version"][:10], number(v)), reverse=True)


def save_marks(root, video_id, numbers):
    """The sentences the listener marked in the statements tab, as marks.json in the video's folder."""
    folder = video_folder(root, video_id)
    sentences = load_sentences(folder)
    if sentences is None:
        raise Fail("the video has no sentences")
    if not isinstance(numbers, list) or not all(isinstance(n, int) and 1 <= n <= len(sentences) for n in numbers):
        raise ValueError(f"sentences must be a list of sentence numbers 1–{len(sentences)}")
    marks = {"sentences": sorted(set(numbers)),
             "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    (folder / "marks.json").write_text(json.dumps(marks, indent=1) + "\n", encoding="utf-8")
    return marks


def video_payload(root, video_id, language, version=None):
    """The video for the viewer, with its current summary, or with version (a date stamp) that kept version."""
    folder = video_folder(root, video_id)
    if version is not None and not (VERSION.fullmatch(version)
                                    and (folder / f"summary.{language}.{version}.json").exists()):
        raise Fail(f"no summary version {version}")
    info = read_json(folder / "info.json", {}) or {}
    try:
        description = (folder / "description.txt").read_text(encoding="utf-8")
    except OSError:
        description = info.get("description") or ""
    summary = read_json(folder / (f"summary.{language}.{version}.json" if version else f"summary.{language}.json"))
    return {
        **{key: info.get(key) for key in (
            "id", "title", "channel", "channel_id", "upload_date", "duration", "view_count", "chapters")},
        "transcript": (info.get("fetch") or {}).get("transcript"),
        "description": description,
        "summary": summary,
        "sentences": load_sentences(folder) if isinstance(summary, dict) and summary.get("statements") else None,
        "marks": (read_json(folder / "marks.json", {}) or {}).get("sentences") or [],
        "version": version,
        "versions": summary_versions(folder, language),
    }


# ---------- summaries started from the viewer ----------

ANALYSIS = SCRIPT.with_name("ANALYSIS.md")
JOBS_DIR = Path.home() / ".yt-skills" / "jobs"
CLAUDE_OVERRIDE = "YT_SUMMARY_CLAUDE"  # environment variable: another program instead of claude, for tests
JOB_TIMEOUT = 30 * 60


def claude_command():
    import shutil
    override = os.environ.get(CLAUDE_OVERRIDE)
    if override:
        return [sys.executable, override] if override.endswith(".py") else [override]
    found = shutil.which("claude")
    return [found] if found else None


JOB_MODES = ("summary", "flow", "statements", "context")
PART_ONLY = {"flow": ("the flow", "Flow only"), "statements": ("the statements", "Statements only"),
             "context": ("the context", "Context only")}


def keep_summary(folder, language, copy=False):
    """Keep the current summary as summary.<lang>.<date>.json (its creation date): moved aside, or with copy=True
    copied, when the current one is changed in place. Returns the kept file, or None without a summary."""
    import shutil
    current = folder / f"summary.{language}.json"
    if not current.exists():
        return None
    created = str((read_json(current, {}) or {}).get("created_at") or "")
    stamp = created[:10] or datetime.fromtimestamp(current.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
    number = 1
    while (folder / f"summary.{language}.{stamp}{'' if number == 1 else f'-{number}'}.json").exists():
        number += 1
    target = folder / f"summary.{language}.{stamp}{'' if number == 1 else f'-{number}'}.json"
    if copy:
        shutil.copy2(current, target)
    else:
        current.rename(target)
    return target


def run_summary(video_id, mode="summary", options=None):
    """Summarize one video with a headless Claude Code run by ANALYSIS.md, or (mode "flow") add only the flow
    to its existing summary. Options of a regenerated summary: "regenerate" (keep a copy of the current one first),
    "model" (instead of the configured one) and "note" (the user's wishes, saved in the summary).
    Returns None, or what went wrong."""
    options = options or {}
    config = load_config()
    root = archive_root(config)
    claude = claude_command()
    if not claude:
        return "the claude command (Claude Code) is not installed"
    folder = video_folder(root, video_id)
    script = SCRIPT.as_posix()
    note = str(options.get("note") or "").strip()
    wishes = f"The user's wishes: {json.dumps(note, ensure_ascii=False)}." if note else "The user's wishes: none."
    kept = None
    if options.get("regenerate"):
        kept = keep_summary(folder, config["language"], copy=True)
    if mode in PART_ONLY:
        what, section = PART_ONLY[mode]
        prompt = (f"Add {what} to the existing summary of the YouTube video `{video_id}` from the local archive "
                  f"({section.lower()}). Read `{ANALYSIS.as_posix()}` and follow its section {section} exactly. "
                  "Run the script "
                  f"exactly as `python \"{script}\" <command> ...`. {wishes} "
                  "Reply with only the result line of that section.")
    else:
        prompt = (f"Summarize the YouTube video `{video_id}` from the local archive. Read `{ANALYSIS.as_posix()}` "
                  f"and follow it exactly. Run the script exactly as `python \"{script}\" <command> ...`. "
                  + ("The old summary is already kept: do not run keep, write the new summary over summary_json. "
                     if kept else "")
                  + f"{wishes} Reply with only the result line from step 5 of ANALYSIS.md.")
    # Edits only inside the archive (its root is the working directory), commands only this script and date.
    command = claude + ["-p", prompt, "--output-format", "json", "--no-session-persistence",
                        "--permission-mode", "acceptEdits"]
    model = options.get("model") or config["model"]
    if model != "inherit":
        command += ["--model", model]
    command += ["--allowedTools", "Read", f"Bash(python \"{script}\":*)", "Bash(date:*)"]

    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = JOBS_DIR / f"{video_id}.log"
    started = time.time()
    with log_path.open("w", encoding="utf-8") as log:
        try:
            result = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                                    text=True, encoding="utf-8", errors="replace", timeout=JOB_TIMEOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired:
            return f"no result after {JOB_TIMEOUT // 60} minutes (log: {log_path})"
        log.write(result.stdout)
    try:
        text = str(json.loads(result.stdout).get("result") or "")
    except (ValueError, AttributeError):
        text = result.stdout

    summary = folder / f"summary.{config['language']}.json"
    if summary.exists() and summary.stat().st_mtime >= started:
        duration = (read_json(folder / "info.json", {}) or {}).get("duration") or 0
        written = read_json(summary, {}) or {}
        sentences = load_sentences(folder)
        problems = summary_problems(written, duration, len(sentences) if sentences is not None else None)
        if not problems and mode in PART_ONLY and not written.get(mode):
            problems = [f"{PART_ONLY[mode][0]} were not written" if mode == "statements"
                        else f"{PART_ONLY[mode][0]} was not written"]
        if problems:
            return f"the summary has problems: {problems[0]} (log: {log_path})"
        if options.get("regenerate"):  # the note is offered again the next time
            written.pop("note", None)
            if note:
                written["note"] = note
            summary.write_text(json.dumps(written, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return None
    lines = [line for line in text.strip().splitlines() if line.strip()]
    reason = lines[-1][:300] if lines else f"claude ended with code {result.returncode}"
    if "authenticate" in text.lower() or "/login" in text:
        reason += " – sign in to Claude Code: run claude in a terminal and type /login"
    return f"{reason} (log: {log_path})"


# Failures after which every further run would fail the same way: the usage limit of the subscription or a lost sign-in.
BLOCKING_ERROR = re.compile(r"usage limit|rate limit|hit your limit|limit reached|resets? at|\b429\b|authenticate|/login",
                            re.IGNORECASE)


class Jobs:
    """Summaries requested in the viewer: a queue worked off by `parallel` headless Claude runs at once."""

    def __init__(self):
        import queue
        import threading
        self.lock = threading.Lock()
        self.queue = queue.Queue()
        self.state = {}  # video id -> {"state": "queued" | "running" | "done" | "error", "mode": ..., "error": "..."}
        self.workers = 0

    def submit(self, root, language, ids, mode="summary", options=None):
        """options (a regenerated summary): {"regenerate": True, "model": ..., "note": ...}"""
        options = options or {}
        queued, skipped = [], {}
        for video_id in ids:
            try:
                folder = video_folder(root, video_id)
                transcript_file(folder)
                summary = folder / f"summary.{language}.json"
                if mode in PART_ONLY:
                    existing = read_json(summary, None) if summary.exists() else None
                    reason = ("it has no summary" if not isinstance(existing, dict)
                              else f"it has {PART_ONLY[mode][0]}" if existing.get(mode) and not options.get("regenerate")
                              else None)
                else:
                    reason = "it has a summary" if summary.exists() and not options.get("regenerate") else None
            except Fail as e:
                reason = str(e)
            with self.lock:
                if not reason and self.state.get(video_id, {}).get("state") in ("queued", "running"):
                    reason = "it is already in progress"
                if reason:
                    skipped[video_id] = reason
                    continue
                self.state[video_id] = {"state": "queued", "mode": mode}
            self.queue.put((video_id, mode, options))
            queued.append(video_id)
        self.start_workers()
        return {"queued": queued, "skipped": skipped}

    def start_workers(self):
        import threading
        parallel = max(1, int(load_config()["parallel"]))
        with self.lock:
            while self.workers < parallel:
                self.workers += 1
                threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        while True:
            with self.lock:  # parallel was lowered in the settings: this worker ends
                if self.workers > max(1, int(load_config()["parallel"])):
                    self.workers -= 1
                    return
            video_id, mode, options = self.queue.get()
            with self.lock:
                self.state[video_id] = {"state": "running", "mode": mode}
            try:
                error = run_summary(video_id, mode, options)
            except Exception as e:  # keep the worker alive whatever one video does
                error = str(e)
            with self.lock:
                self.state[video_id] = ({"state": "error", "mode": mode, "error": error} if error
                                        else {"state": "done", "mode": mode})
            if error and BLOCKING_ERROR.search(error):
                self.cancel_queued("not started, because another video failed: " + error)

    def cancel_queued(self, reason):
        """Drop the videos still waiting, so they do not fail one after another; they can be started again later."""
        import queue
        while True:
            try:
                video_id, mode, _ = self.queue.get_nowait()
            except queue.Empty:
                return
            with self.lock:
                self.state[video_id] = {"state": "error", "mode": mode, "error": reason}

    def snapshot(self):
        with self.lock:
            return {video_id: dict(job) for video_id, job in self.state.items()}

    def busy(self):
        with self.lock:
            return sum(1 for job in self.state.values() if job["state"] in ("queued", "running"))


JOBS = Jobs()
# ---------- adding videos from the viewer: it runs fetch.py ----------
FETCH_TIMEOUT = 5 * 60  # a search or an overview; downloads have no limit
NO_FETCH = "yt-dlp is not installed for this skill"
FETCH_TYPES = ("video", "short", "stream", "podcast")
PLAN_NAME = re.compile(r"plan-\d{8}-\d{6}\.json")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def fetch_command():
    """[python, fetch.py] with the Python of .venv, which has yt-dlp; None before the skill created it."""
    python = SCRIPT.with_name(".venv") / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [str(python), str(SCRIPT.with_name("fetch.py"))] if python.exists() else None


def fetch_process(args, **options):
    return subprocess.Popen(fetch_command() + args, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                            errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0, **options)


def last_line(text, fallback):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return (lines[-1].removeprefix("ERROR: ") if lines else fallback)[:400]


def run_fetch(args):
    """A fetch.py command that prints JSON (search, survey --json): (data, None) or (None, what went wrong)."""
    if not fetch_command():
        return None, NO_FETCH
    process = fetch_process(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = process.communicate(timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        process.kill()
        return None, f"YouTube did not answer in {FETCH_TIMEOUT // 60} minutes"
    if process.returncode == 0:
        try:
            return json.loads(out), None
        except ValueError:
            pass
    return None, last_line(out + "\n" + err, f"fetch.py ended with code {process.returncode}")


def archived_ids(root):
    try:
        with (root / "index.csv").open(encoding="utf-8", newline="") as f:
            return {row["video_id"] for row in csv.DictReader(f)}
    except OSError:
        return set()


class Downloads:
    """Videos added in the viewer: downloads by fetch.py, one at a time (YouTube limits fast requests)."""

    def __init__(self):
        import queue
        import threading
        self.lock = threading.Lock()
        self.queue = queue.Queue()
        self.items = []  # newest last: {"id", "title", "state", "done", "total", "last", "result", "error", "added", "summaries"}
        self.worker = None

    def submit(self, task):
        import threading
        with self.lock:
            item = {"id": len(self.items) + 1, "title": task["title"], "state": "queued", "done": 0,
                    "total": len(task["ids"]) if task.get("ids") else None, "last": "", "result": "", "error": None,
                    "added": 0, "summaries": 0}
            self.items.append(item)
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self.work, daemon=True)
                self.worker.start()
        self.queue.put((item, task))
        return dict(item)

    def work(self):
        while True:
            item, task = self.queue.get()
            self.update(item, state="running")
            try:
                error = self.run(item, task)
            except Exception as e:  # keep the worker alive whatever one download does
                error = str(e)
            self.update(item, state="error" if error else "done", error=error)

    def update(self, item, **changes):
        with self.lock:
            item.update(changes)

    def run(self, item, task):
        config = load_config()
        root = archive_root(config)
        before = archived_ids(root)
        if task.get("plan"):
            commands = [["download", "--plan", str(root / ".plans" / task["plan"]), "--progress-every", "1"]
                        + (["--sample"] if task.get("sample") else [])]
        else:
            commands = [["download", "--", f"https://www.youtube.com/watch?v={video_id}"] for video_id in task["ids"]]
        error = None
        for number, args in enumerate(commands, 1):
            process = fetch_process(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output = []
            for line in process.stdout:
                line = line.rstrip()
                output.append(line)
                if match := re.match(r"To process: (\d+)", line):
                    if task.get("plan"):
                        self.update(item, total=int(match[1]))
                elif match := re.match(r"\[(\d+)/(\d+)\] (.*)", line):
                    self.update(item, last=match[3], **({"done": int(match[1])} if task.get("plan") else {}))
                elif line.startswith("Summary:"):
                    self.update(item, result=line.removeprefix("Summary:").strip())
            code = process.wait()
            if not task.get("plan"):
                self.update(item, done=number)
            if code:
                text = "\n".join(output)
                stop = next((line for line in output if line.startswith(("STOPPED", "INTERRUPTED"))), None)
                error = (stop or last_line(text, f"fetch.py ended with code {code}"))[:400]
                if code == 3:  # rate limited: the rest would fail the same way
                    break
        added = sorted(archived_ids(root) - before)
        summaries = 0
        if task.get("summarize") and added and claude_command():
            summaries = len(JOBS.submit(root, config["language"], added)["queued"])
        self.update(item, added=len(added), summaries=summaries)
        return error

    def snapshot(self):
        with self.lock:
            return [dict(item) for item in self.items[-10:]]

    def busy(self):
        with self.lock:
            return sum(1 for item in self.items if item["state"] in ("queued", "running"))


DOWNLOADS = Downloads()


def add_request(path, body):
    """The POST requests of the add dialog: (data, status)."""
    if not fetch_command():
        return {"error": NO_FETCH}, 409
    text = lambda key, limit: body.get(key) if isinstance(body.get(key), str) and 0 < len(body[key].strip()) <= limit else None
    if path == "/api/add/search":
        query = text("query", 200)
        if not query:
            return {"error": "bad request"}, 400
        data, error = run_fetch(["search", "--limit", "12", "--", query.strip()])
    elif path == "/api/add/survey":
        url = text("url", 500)
        types = body.get("types") or []
        since = body.get("since") or ""
        if (not url or not isinstance(types, list) or not set(types) <= set(FETCH_TYPES)
                or not isinstance(since, str) or (since and not DATE.fullmatch(since))):
            return {"error": "bad request"}, 400
        args = ["survey", "--json"] + (["--types", ",".join(types)] if types else []) + (["--since", since] if since else [])
        data, error = run_fetch(args + ["--", url.strip()])
    else:  # /api/add/download: a plan from an overview, or videos picked from the search
        plan = body.get("plan")
        ids = body.get("ids") or []
        title = (text("title", 300) or "").strip()
        if plan is not None and not (isinstance(plan, str) and PLAN_NAME.fullmatch(plan)):
            return {"error": "bad request"}, 400
        if not isinstance(ids, list) or not all(isinstance(i, str) and VIDEO_ID.fullmatch(i) for i in ids) \
                or bool(plan) == bool(ids) or len(ids) > 50:
            return {"error": "bad request"}, 400
        return DOWNLOADS.submit({"title": title, "plan": plan, "ids": ids, "sample": bool(body.get("sample")),
                                 "summarize": bool(body.get("summarize"))}), 200
    return (data, 200) if error is None else ({"error": error}, 502)


# Pages the server hands out carry this key; a request to start summaries must send it back,
# so other websites open in the browser cannot start them.
TOKEN = __import__("secrets").token_urlsafe(24)


def make_handler(port):
    import hmac
    import http.server

    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            origin = self.headers.get("Origin")
            if (self.headers.get("Host") not in allowed_hosts
                    or (origin and origin.removeprefix("http://") not in allowed_hosts)
                    or not hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN)):
                return self.send_error(403)
            path = urllib.parse.urlsplit(self.path).path
            marks = re.fullmatch(r"/api/marks/([\w-]{11})", path)
            if not marks and path not in ("/api/summarize", "/api/settings", "/api/add/search", "/api/add/survey",
                                          "/api/add/download"):
                return self.send_error(404)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.send_error(400)
            if path == "/api/settings":
                return self.save_settings(body)
            if marks:
                try:
                    return self.send_json(save_marks(archive_root(load_config()), marks[1], body.get("sentences")))
                except (Fail, ValueError) as e:
                    return self.send_json({"error": str(e)}, 400)
            if path.startswith("/api/add/"):
                return self.send_json(*add_request(path, body))
            try:
                ids = [i for i in body.get("ids", []) if isinstance(i, str) and VIDEO_ID.fullmatch(i)][:1000]
                mode = body.get("mode", "summary")
                options = {}
                if body.get("regenerate"):  # from the regenerate button: one video, an own model and note
                    model, note = body.get("model") or "", body.get("note") or ""
                    if (len(ids) != 1 or not isinstance(model, str) or (model and not MODEL_NAME.fullmatch(model))
                            or not isinstance(note, str) or len(note) > NOTE_LIMIT):
                        raise ValueError
                    options = {"regenerate": True, "model": model.strip().lower(), "note": note.strip()}
                if mode not in JOB_MODES:
                    raise ValueError
            except (ValueError, AttributeError, TypeError):
                return self.send_error(400)
            config = load_config()
            return self.send_json(JOBS.submit(archive_root(config), config["language"], ids, mode, options))

        def save_settings(self, body):
            changes, problem = apply_settings(body)
            if problem:
                return self.send_json({"field": problem[0], "error": problem[1]}, 400)
            restart = "summary.port" in changes
            self.send_json({"saved": sorted(changes), "restart": restart, "settings": settings_payload()})
            if restart:  # serve on the new port: start the new server, then end this one
                import threading

                def move():
                    spawn_server()
                    self.server.shutdown()
                threading.Timer(0.3, move).start()

        def do_GET(self):
            # Only pages opened on this computer's own address may read the archive (no DNS rebinding).
            if self.headers.get("Host") not in allowed_hosts:
                return self.send_error(403)
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            config = load_config()
            root = archive_root(config)
            language = config["language"]
            try:
                if path == "/" or re.fullmatch(r"/[vcp]/[\w-]+", path):
                    page = VIEWER.read_text(encoding="utf-8").replace("{{TOKEN}}", TOKEN)
                    return self.send_body(page.encode("utf-8"), "text/html; charset=utf-8")
                if path == "/api/health":
                    return self.send_json({"app": "yt", "pid": os.getpid(), "root": str(root),
                                           "script": SCRIPT_STAMP, "busy": JOBS.busy() + DOWNLOADS.busy()})
                if path == "/api/config":
                    shown, labels = page_labels(root, config)
                    return self.send_json({"language": language, "ui_language": shown, "labels": labels,
                                           "model": config["model"], "models": list(MODELS),
                                           "summarize": claude_command() is not None,
                                           "add": fetch_command() is not None})
                if path == "/api/settings":
                    return self.send_json(settings_payload())
                if path == "/api/jobs":
                    return self.send_json(JOBS.snapshot())
                if path == "/api/downloads":
                    return self.send_json(DOWNLOADS.snapshot())
                if path == "/api/videos":
                    return self.send_json(list_videos(root, language))
                if path == "/api/playlists":
                    return self.send_json(list_playlists(root))
                if match := re.fullmatch(r"/api/video/([\w-]+)", path):
                    version = urllib.parse.parse_qs(url.query).get("version", [None])[0]
                    return self.send_json(video_payload(root, match[1], language, version))
                if match := re.fullmatch(r"/api/thumb/([\w-]+)", path):
                    return self.send_body((video_folder(root, match[1]) / "thumbnail.jpg").read_bytes(), "image/jpeg",
                                          cache="max-age=86400")
            except (Fail, OSError) as e:
                return self.send_json({"error": str(e)}, 404)
            self.send_error(404)

        def send_json(self, data, status=200):
            self.send_body(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8",
                           status)

        def send_body(self, body, content_type, status=200, cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


# The running server reports which version of this script it runs, so start can replace an outdated one.
SCRIPT_STAMP = f"{SCRIPT.stat().st_mtime_ns}:{VIEWER.stat().st_mtime_ns if VIEWER.exists() else 0}"


def server_status(port):
    """The health answer of a viewer server on the port, or None when none answers."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None
    return data if data.get("app") == "yt" else None


def stop_server(status):
    import signal
    os.kill(status["pid"], signal.SIGTERM)
    for _ in range(20):
        if not server_status(load_config()["port"]):
            return
        time.sleep(0.25)


def spawn_server():
    """Run `serve` as a background process that outlives this command and the console."""
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    command = [str(windowless if windowless.exists() else python), str(SCRIPT), "serve"]
    SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = SERVER_LOG.open("a", encoding="utf-8")
    options = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": log, "close_fds": True}
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:  # leave the job of the calling console, so closing it does not stop the server
            subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except OSError:
            subprocess.Popen(command, creationflags=flags, **options)
    else:
        subprocess.Popen(command, start_new_session=True, **options)


# ---------- commands ----------

def cmd_config(args):
    """Show or change the archive folder and the summary section of the config; the rest stays as it is."""
    stored = read_json(CONFIG_PATH, {}) or {}
    if args.set_output_dir:
        path = Path(args.set_output_dir).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        # Write the defaults of the downloads too, so they are visible and editable.
        stored = {**stored, "output_dir": path.as_posix(), "fetch": {**DEFAULT_FETCH_CONFIG, **(stored.get("fetch") or {})}}
        save_config(stored)
    section = stored.setdefault("summary", {})
    changes = {"language": args.set_language and args.set_language.strip().lower(),
               "model": args.set_model and args.set_model.strip().lower(),
               "parallel": args.set_parallel, "port": args.set_port}
    changes = {key: value for key, value in changes.items() if value}
    if changes:
        section.update(changes)
        save_config(stored)
    print(json.dumps({
        "config": str(CONFIG_PATH),
        "output_dir": stored.get("output_dir"),
        "fetch": {**DEFAULT_FETCH_CONFIG, **(stored.get("fetch") or {})},
        "summary": {**DEFAULT_SUMMARY_CONFIG, **section},
        "language_set": "language" in section,
        "model_set": "model" in section,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_find(args):
    config = load_config()
    root = archive_root(config)
    words = plain(" ".join(args.words)).split()
    channels = [c for c in list_channels(root) if matches(words, c.get("title"), c.get("handle"))]
    playlists = [p for p in list_playlists(root) if matches(words, p["title"])]
    videos = [v for v in list_videos(root, config["language"]) if matches(words, v["title"], v["channel"])]
    for c in channels:
        print(f"Channel: {c.get('title')} · {c.get('handle') or ''} · {c.get('id')}")
    for p in playlists:
        print(f"Playlist: {p['title']} · {len(p['videos'])} videos · {p['id']}")
    for v in sorted(videos, key=lambda v: v["upload_date"], reverse=True)[:30]:
        state = " · summary" if v["summary"] else ("" if v["transcript"] else " · no transcript")
        print(f"Video: {v['id']} · {v['upload_date']} · {hms(v['duration'])} · {v['type']} · {v['channel']} · "
              f"{v['title']}{state}")
    if len(videos) > 30:
        print(f"… and {len(videos) - 30} more videos; add words to narrow it down")
    print(f"Found: {len(channels)} channels, {len(playlists)} playlists, {len(videos)} videos")
    return 0


TYPE_NAMES = {"video": "videos", "short": "shorts", "stream": "streams", "podcast": "podcasts"}


def cmd_plan(args):
    config = load_config()
    root = archive_root(config)
    language = config["language"]
    kind, list_id, title, checked_at = resolve_list(root, args.target)
    videos = list_videos(root, language)
    missing = 0
    if kind == "channel":
        chosen = sorted((v for v in videos if v["channel_id"] == list_id), key=lambda v: v["upload_date"], reverse=True)
    else:
        by_id = {v["id"]: v for v in videos}
        order = next(p for p in list_playlists(root) if p["id"] == list_id)["videos"]
        chosen = [by_id[i] for i in order if i in by_id]
        missing = len(order) - len(chosen)
    types = set(args.types.split(",")) if args.types else None
    if types and not types <= set(FETCH_TYPES):
        raise Fail(f"unknown type in {args.types}; allowed: {', '.join(FETCH_TYPES)}")
    if args.since and not DATE.fullmatch(args.since):
        raise Fail("--since must be YYYY-MM-DD")
    chosen = [v for v in chosen if (not types or v["type"] in types) and (not args.since or v["upload_date"] >= args.since)]
    todo = [v for v in chosen if v["transcript"] and (args.refresh or not v["summary"])]
    summarized = sum(1 for v in chosen if v["transcript"] and v["summary"])
    no_transcript = sum(1 for v in chosen if not v["transcript"])

    checked = f" · last checked on YouTube: {checked_at[:10]}" if checked_at else ""
    print(f"Target: {kind} {title} ({list_id}){checked}")
    filters = [f"types: {args.types}" if args.types else "", f"since {args.since}" if args.since else ""]
    print(f"Videos in the archive: {len(chosen)}" + "".join(f" · {f}" for f in filters if f))
    if missing and not any(filters):
        print(f"Not in the archive: {missing} videos of the playlist")
    if not todo:
        print("Nothing to summarize." + (f" {summarized} videos already have a summary." if summarized else ""))
        print(f"Page: {list_page(config['port'], kind, list_id)}")
        return 0

    rows = []
    for type_, name in TYPE_NAMES.items():
        of_type = [v for v in todo if v["type"] == type_]
        if of_type:
            rows.append((name, len(of_type), hms(sum(v["duration"] for v in of_type))))
    others = [v for v in todo if v["type"] not in TYPE_NAMES]
    if others:
        rows.append(("other", len(others), hms(sum(v["duration"] for v in others))))
    rows.append(("total", len(todo), hms(sum(v["duration"] for v in todo))))
    widths = [max(len(str(r[i])) for r in rows + [("To summarize", "Count", "Total")]) for i in range(3)]
    for row in [("To summarize", "Count", "Total")] + rows:
        print(" | ".join(str(cell).ljust(width) for cell, width in zip(row, widths)).rstrip())
    skipped = [f"{summarized} with a summary" if summarized and not args.refresh else "",
               f"{no_transcript} without transcript" if no_transcript else ""]
    if any(skipped):
        print("Skipped: " + ", ".join(s for s in skipped if s))

    sample = []
    if args.sample_of:
        downloaded = (read_json(args.sample_of, {}) or {}).get("sample") or []
        sample = [v for v in todo if v["id"] in downloaded]
        if not sample:
            raise Fail(f"no video of the sample in {args.sample_of} can be summarized")
    elif len(todo) > 3:
        def views(v):
            info = read_json(root / "channels" / v["channel_id"] / v["id"] / "info.json", {}) or {}
            return info.get("view_count") or 0
        sample = sorted(todo, key=views, reverse=True)[:3]
    if sample:
        print(f"Sample ({len(sample)} most viewed):")
        for number, v in enumerate(sample, 1):
            print(f"  {number}. {v['title']} · {hms(v['duration'])}")

    created = datetime.now(timezone.utc)
    plan_path = root / ".plans" / f"summary-{created:%Y%m%d-%H%M%S}.json"
    number = 1
    while plan_path.exists():
        number += 1
        plan_path = plan_path.with_name(f"summary-{created:%Y%m%d-%H%M%S}-{number}.json")
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps({
        "created_at": created.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "created": created.timestamp(),
        "kind": kind, "id": list_id, "title": title, "language": language, "refresh": args.refresh,
        "videos": [v["id"] for v in todo],
        "sample": [v["id"] for v in sample],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Plan: {plan_path}")
    print(f"Page: {list_page(config['port'], kind, list_id)}")
    return 0


def cmd_status(args):
    """Done means the video got its summary after the plan was made."""
    plan = read_json(args.plan)
    if not isinstance(plan, dict):
        raise Fail(f"{args.plan} does not exist or is not a plan")
    root = archive_root(load_config())
    ids = plan["sample"] if args.sample and plan["sample"] else plan["videos"]
    done, remaining = [], []
    for video_id in ids:
        summary = video_folder(root, video_id) / f"summary.{plan['language']}.json"
        is_done = summary.exists() and summary.stat().st_mtime >= plan["created"]
        (done if is_done else remaining).append(video_id)
    print(f"Done: {len(done)}/{len(ids)} · remaining: {len(remaining)}")
    if remaining:
        print("Remaining: " + " ".join(remaining))
    if args.sample and plan["sample"]:
        print(f"Rest of the plan after the sample: {len(plan['videos']) - len(plan['sample'])}")
    return 0


def cmd_info(args):
    config = load_config()
    root = archive_root(config)
    folder = video_folder(root, args.video_id)
    raw, transcript = transcript_file(folder)
    language = config["language"]
    labels = labels_file(root, language)
    translated = read_json(labels, {}) or {}
    missing = {} if language == "en" else {k: v for k, v in LABELS.items() if k not in translated}
    print(json.dumps({
        "folder": str(folder),
        "info": str(folder / "info.json"),
        "description": str(folder / "description.txt"),
        "transcript_md": str(raw.with_suffix(".md")),
        "transcript_json3": str(raw),
        "transcript": transcript,
        "summary_language": language,
        "summary_json": str(folder / f"summary.{language}.json"),
        "summary_exists": (folder / f"summary.{language}.json").exists(),
        "page": f"http://127.0.0.1:{config['port']}/v/{args.video_id}",
        "labels_file": str(labels),
        "labels_to_translate": missing,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_locate(args):
    root = archive_root(load_config())
    raw, _ = transcript_file(video_folder(root, args.video_id))
    words = timed_words(raw)
    for phrase in args.phrases:
        hits = locate(words, phrase)
        shown = ", ".join(f"{h} ({hms(h)})" for h in hits[:5]) + (" …" if len(hits) > 5 else "")
        print(f"{phrase!r}: {shown or 'not found'}")
    return 0


def cmd_silences(args):
    config = load_config()
    folder = video_folder(archive_root(config), args.video_id)
    raw, _ = transcript_file(folder)
    duration = (read_json(folder / "info.json", {}) or {}).get("duration") or 0
    found = silences(raw, duration)
    for start, end in found:
        print(f"silence {start} {end}  ({hms(start)}–{hms(end)}, {hms(end - start)} without speech)")
    print(f"Silences: {len(found)} (at least {SILENCE_SECONDS} s without speech)")
    return 0


def cmd_sentences(args):
    config = load_config()
    folder = video_folder(archive_root(config), args.video_id)
    found = load_sentences(folder, create=True)
    for number, sentence in enumerate(found, 1):
        print(f"{number} [{hms(sentence['start'])}] {sentence['text']}")
    print(f"Sentences: {len(found)} (saved in {sentences_file(folder)})")
    return 0


def cmd_keep(args):
    """Move the current summary aside under its creation date, so a new analysis never overwrites it."""
    config = load_config()
    kept = keep_summary(video_folder(archive_root(config), args.video_id), config["language"])
    print(f"Kept: {kept}" if kept else "No summary yet, nothing to keep.")
    return 0


def cmd_check(args):
    config = load_config()
    folder = video_folder(archive_root(config), args.video_id)
    source = folder / f"summary.{config['language']}.json"
    summary = read_json(source)
    if not isinstance(summary, dict):
        raise Fail(f"{source} does not exist or is not valid JSON")
    duration = (read_json(folder / "info.json", {}) or {}).get("duration") or 0
    sentences = load_sentences(folder)
    problems = summary_problems(summary, duration, len(sentences) if sentences is not None else None)
    for problem in problems:
        print(f"PROBLEM: {problem}")
    if problems:
        return 1
    flow = f", {len(summary['flow'])} flow segments" if summary.get("flow") else ", no flow"
    if summary.get("statements"):
        flow += f", {summary['statements']['sentences']} sentences in {len(summary['statements']['thoughts'])} thoughts"
    if summary.get("context"):
        context = summary["context"]
        flow += f", context: {len(context['people'])} people, {len(context['tools'])} tools"
    highlights = sum(1 for idea in summary["ideas"] if idea.get("highlight"))
    print(f"OK: {len(summary['topics'])} topics, {len(summary['ideas'])} ideas ({highlights} highlighted){flow}")
    return 0


def cmd_start(args):
    config = load_config()
    archive_root(config)
    port = config["port"]
    status = server_status(port)
    if status and status.get("script") != SCRIPT_STAMP:
        if status.get("busy"):  # never cut off summaries being made; the update waits for the next start
            print(f"Note: the server runs an older version but is making {status['busy']} summaries; not restarted.")
        else:
            stop_server(status)  # runs an older version of the skill
            status = None
    if status:
        print(f"Server: http://127.0.0.1:{port}/ (already running)")
    else:
        spawn_server()
        for _ in range(40):
            if server_status(port):
                break
            time.sleep(0.25)
        else:
            raise Fail(f"the server did not start on port {port}; see {SERVER_LOG}")
        print(f"Server: http://127.0.0.1:{port}/ (started)")
    url = f"http://127.0.0.1:{port}/" + (f"v/{args.video_id}" if args.video_id else "")
    if args.video_id:
        print(f"Video: {url}")
    if args.open:
        import webbrowser
        webbrowser.open(url)
    return 0


def cmd_stop(args):
    status = server_status(load_config()["port"])
    if not status:
        print("Server is not running.")
        return 0
    stop_server(status)
    print("Server stopped.")
    return 0


def cmd_serve(args):
    import http.server
    config = load_config()
    archive_root(config)
    # On Windows address reuse lets a second server bind a port that is already taken; fail instead.
    http.server.ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", config["port"]), make_handler(config["port"]))
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} serving http://127.0.0.1:{config['port']}/ (pid {os.getpid()})",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def main():
    if sys.stdout:  # pythonw has no console
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    config_parser = commands.add_parser("config")
    config_parser.add_argument("--set-output-dir")
    config_parser.add_argument("--set-language")
    config_parser.add_argument("--set-model")
    config_parser.add_argument("--set-parallel", type=int)
    config_parser.add_argument("--set-port", type=int)
    commands.add_parser("find").add_argument("words", nargs="+")
    plan_parser = commands.add_parser("plan")
    plan_parser.add_argument("target")
    plan_parser.add_argument("--refresh", action="store_true")
    plan_parser.add_argument("--types")
    plan_parser.add_argument("--since")
    plan_parser.add_argument("--sample-of")
    status_parser = commands.add_parser("status")
    status_parser.add_argument("plan")
    status_parser.add_argument("--sample", action="store_true")
    for name in ("info", "keep", "check", "silences", "sentences"):
        commands.add_parser(name).add_argument("video_id")
    locate_parser = commands.add_parser("locate")
    locate_parser.add_argument("video_id")
    locate_parser.add_argument("phrases", nargs="+")
    start_parser = commands.add_parser("start")
    start_parser.add_argument("video_id", nargs="?")
    start_parser.add_argument("--open", action="store_true")
    commands.add_parser("stop")
    commands.add_parser("serve")

    # Video IDs may start with "-" (e.g. -LJhQyfiFHU); argparse would take such an ID for an option.
    argv = sys.argv[1:]
    if len(argv) > 1 and argv[0] in ("info", "keep", "check", "locate", "start", "silences", "sentences") \
            and argv[1].startswith("-") and argv[1] not in ("-h", "--help", "--open", "--"):
        argv.insert(1, "--")
    args = parser.parse_args(argv)
    handler = {"config": cmd_config, "find": cmd_find, "plan": cmd_plan, "status": cmd_status, "info": cmd_info, "locate": cmd_locate, "silences": cmd_silences, "sentences": cmd_sentences, "keep": cmd_keep, "check": cmd_check,
               "start": cmd_start, "stop": cmd_stop, "serve": cmd_serve}[args.command]
    try:
        return handler(args)
    except Fail as e:
        print(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
