"""Factual status-code and response-body helpers for autorize.

No automatic verdict is computed here. autorize only records the baseline
(victim) and attacker HTTP status codes plus a factual body comparison; the
user decides what they mean.
"""
import json

# Keep a single finding small enough for JSON/HTML while still useful.
MAX_DIFF_ITEMS = 200
MAX_DIFF_TEXT = 500


def normalize_status(value):
    """Return an int HTTP code when possible, else a trimmed string/None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return text


def code_pair(baseline_status, attacker_status):
    """Return only the two raw HTTP status codes, without any verdict."""
    return {
        "baseline_http_status": normalize_status(baseline_status),
        "attacker_http_status": normalize_status(attacker_status),
    }


def _json_value(text):
    """Parse a body as JSON; return (value, True) only for real JSON text."""
    if not isinstance(text, str) or not text.strip():
        return None, False
    try:
        return json.loads(text), True
    except (ValueError, TypeError, RecursionError):
        return None, False


def _short(value):
    """Compact scalar/object for a diff entry (JSON-safe)."""
    if isinstance(value, (dict, list)):
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    else:
        text = "" if value is None else str(value)
    if len(text) > MAX_DIFF_TEXT:
        return text[: MAX_DIFF_TEXT - 12] + "...[cut]"
    return text


def _diff_values(baseline, attacker, path, out):
    """Append factual JSON differences as flat path entries."""
    if len(out) >= MAX_DIFF_ITEMS:
        return
    if isinstance(baseline, dict) and isinstance(attacker, dict):
        for key in sorted(set(baseline) | set(attacker)):
            child = f"{path}.{key}" if path != "$" else f"$.{key}"
            if key not in baseline:
                out.append({
                    "path": child, "kind": "added",
                    "baseline": None, "attacker": _short(attacker[key]),
                })
            elif key not in attacker:
                out.append({
                    "path": child, "kind": "removed",
                    "baseline": _short(baseline[key]), "attacker": None,
                })
            else:
                _diff_values(baseline[key], attacker[key], child, out)
            if len(out) >= MAX_DIFF_ITEMS:
                return
        return
    if isinstance(baseline, list) and isinstance(attacker, list):
        for index in range(max(len(baseline), len(attacker))):
            child = f"{path}[{index}]"
            if index >= len(baseline):
                out.append({
                    "path": child, "kind": "added",
                    "baseline": None, "attacker": _short(attacker[index]),
                })
            elif index >= len(attacker):
                out.append({
                    "path": child, "kind": "removed",
                    "baseline": _short(baseline[index]), "attacker": None,
                })
            else:
                _diff_values(baseline[index], attacker[index], child, out)
            if len(out) >= MAX_DIFF_ITEMS:
                return
        return
    if baseline != attacker:
        out.append({
            "path": path, "kind": "changed",
            "baseline": _short(baseline), "attacker": _short(attacker),
        })


def compare_bodies(baseline, attacker):
    """Return a factual comparison of baseline vs attacker response bodies.

    Fields are intentionally descriptive, never a VULN/SAFE verdict:
    - equal: both parsed/text bodies are identical
    - format: json | text | empty | unavailable
    - baseline_empty / attacker_empty
    - diff: list of added/removed/changed path entries (capped)
    """
    baseline_text = "" if baseline is None else str(baseline)
    attacker_text = "" if attacker is None else str(attacker)
    baseline_empty = not baseline_text.strip()
    attacker_empty = not attacker_text.strip()

    if baseline is None or attacker is None:
        return {
            "equal": False,
            "format": "unavailable",
            "baseline_empty": baseline_empty,
            "attacker_empty": attacker_empty,
            "baseline_len": len(baseline_text),
            "attacker_len": len(attacker_text),
            "diff": [],
            "diff_truncated": False,
        }

    baseline_json, baseline_is_json = _json_value(baseline_text)
    attacker_json, attacker_is_json = _json_value(attacker_text)

    if baseline_is_json and attacker_is_json:
        diff = []
        _diff_values(baseline_json, attacker_json, "$", diff)
        return {
            "equal": baseline_json == attacker_json,
            "format": "json",
            "baseline_empty": baseline_empty,
            "attacker_empty": attacker_empty,
            "baseline_len": len(baseline_text),
            "attacker_len": len(attacker_text),
            "diff": diff,
            "diff_truncated": len(diff) >= MAX_DIFF_ITEMS,
        }

    if baseline_empty and attacker_empty:
        return {
            "equal": True,
            "format": "empty",
            "baseline_empty": True,
            "attacker_empty": True,
            "baseline_len": 0,
            "attacker_len": 0,
            "diff": [],
            "diff_truncated": False,
        }

    equal = baseline_text == attacker_text
    diff = []
    if not equal:
        diff.append({
            "path": "$", "kind": "changed",
            "baseline": _short(baseline_text),
            "attacker": _short(attacker_text),
        })
    return {
        "equal": equal,
        "format": "text",
        "baseline_empty": baseline_empty,
        "attacker_empty": attacker_empty,
        "baseline_len": len(baseline_text),
        "attacker_len": len(attacker_text),
        "diff": diff,
        "diff_truncated": False,
    }


def compare_json_bodies(baseline, attacker):
    """Alias kept for the plan/API name: factual JSON body comparison."""
    return compare_bodies(baseline, attacker)
