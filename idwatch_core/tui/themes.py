"""idwatch TUI theme and color helpers (dark only, hardcoded per spec)."""
from rich.text import Text
from textual.theme import Theme

BACKGROUND = "#1a1b26"
PANEL = "#24283b"
TEXT = "#c0caf5"
ACCENT = "#7aa2f7"
SUCCESS = "#9ece6a"
WARNING = "#e0af68"
ERROR = "#f7768e"
PUT_PATCH = "#ff9e64"
POST = "#e0af68"
GET_HEAD = "#9ece6a"
SEED_MATCH = "#7dcfff"
MISMATCH = "#f7768e"
BULK = "#e0af68"
DIMMED = "#565f89"
BORDER = "#414868"
SELECTED_BG = "on #3a3f5a"

IDWATCH_THEME = Theme(
    name="idwatch",
    primary=ACCENT,
    secondary=SEED_MATCH,
    warning=WARNING,
    error=ERROR,
    success=SUCCESS,
    accent=SEED_MATCH,
    foreground=TEXT,
    background=BACKGROUND,
    surface=PANEL,
    panel=PANEL,
    dark=True,
)


def method_color(method):
    """DELETE red, PUT/PATCH orange, POST yellow, GET/HEAD green."""
    m = (method or "").upper()
    if m == "DELETE":
        return ERROR
    if m in ("PUT", "PATCH"):
        return PUT_PATCH
    if m == "POST":
        return POST
    if m in ("GET", "HEAD"):
        return GET_HEAD
    return TEXT


def method_text(method):
    m = (method or "").upper()
    return Text(m, style=f"bold {method_color(m)}")


STATUS_STYLE = {
    "TODO": DIMMED,
    "TESTED": ACCENT,
    "VULN": f"bold {ERROR}",
    "SAFE": SUCCESS,
    "SKIP": DIMMED,
}


def status_text(status):
    value = (status or "TODO").upper()
    return Text(value, style=STATUS_STYLE.get(value, DIMMED))


def http_status_text(status):
    """Colored HTTP response code (baseline) for the Endpoints table."""
    raw = "" if status is None else str(status).strip()
    if not raw:
        return Text("-", style=DIMMED)
    try:
        code = int(raw)
    except ValueError:
        return Text(raw, style=DIMMED)
    if 200 <= code < 300:
        style = SUCCESS
    elif 300 <= code < 400:
        style = WARNING
    elif code >= 400:
        style = ERROR
    else:
        style = DIMMED
    return Text(raw, style=style)



