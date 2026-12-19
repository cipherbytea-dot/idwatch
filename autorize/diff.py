"""Factual status-code helpers for autorize.

No automatic verdict is computed here. autorize only records the baseline
(victim) and attacker HTTP status codes; the user decides what they mean.
"""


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
