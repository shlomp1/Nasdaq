"""
Settings from config.json (next to this file; override the path with the NASDAQ_CONFIG
environment variable).

config.json holds every default value of the tools. A command-line option always wins
over the file, and a key that is missing (or null where a value is needed) falls back to
the built-in default, so the file can be trimmed to just the values you want to change.
Changes apply the next time a program starts (restart the web server after editing).
"""
import json
import os
import re
from pathlib import Path

CONFIG_FILE = Path(os.environ.get("NASDAQ_CONFIG") or Path(__file__).with_name("config.json"))

# "(default 20 50 100" / "(default 1,000,000" (or the Hebrew "ברירת מחדל 20") inside an
# option's help text; the number is rewritten from the configured default so the help
# never shows a stale value.
_NUMBER = r"-?\d+(?:,\d{3})*(?:\.\d+)?"
DEFAULT_IN_HELP = re.compile(rf"(\(default |ברירת מחדל )({_NUMBER}(?: {_NUMBER})*)")

_data = None


def _load():
    global _data
    if _data is None:
        _data = {}
        if CONFIG_FILE.is_file():
            try:
                _data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except ValueError as e:
                raise SystemExit(f"{CONFIG_FILE}: not valid JSON ({e})")
            if not isinstance(_data, dict):
                raise SystemExit(f"{CONFIG_FILE}: the top level must be a JSON object.")
    return _data


def get(path, default=None):
    """Value at a dotted path, e.g. get("web.port", 8081); `default` when absent/null."""
    node = _load()
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return default if node is None else node


def section(path):
    """The JSON object at a dotted path ({} when absent)."""
    node = get(path, {})
    return node if isinstance(node, dict) else {}


def with_default(text, value):
    """`text` with the number after "(default " replaced by `value` (no-op for non-numbers)."""
    shown = format_default(value)
    if shown is None or not text:
        return text
    return DEFAULT_IN_HELP.sub(lambda m: m.group(1) + shown, text)


def format_default(value):
    """How a default is written in help text: 5.0 -> 5, 1000000 -> 1,000,000, lists joined."""
    if isinstance(value, (list, tuple)):
        parts = [format_default(v) for v in value]
        return None if None in parts else " ".join(parts)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if abs(value) >= 1000:
        return f"{value:,.0f}" if value == int(value) else f"{value:,}"
    return f"{value:g}"
