"""Toulouse Air Intelligence — NiceGUI dashboard with embedded analyst."""

from __future__ import annotations

import base64
import hmac
import json
import os
import uuid
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from nicegui import app, run, ui

from app import charts, db
from app.i18n import INFLUENCE, STRINGS, THINKING, t
from app.services import answer_question, synthesize_speech, transcribe_audio

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
app.add_static_files("/assets", ROOT / "assets")

CSV_PATH = ROOT / "data" / "qualidade_ar_toulouse.csv"
_BLOCKED_SECRETS = {"", "change-me", "toulouse-air-dev-secret"}

_FRAME: pd.DataFrame | None = None
_MONGO_OK = False
# Visitor fal keys live here, keyed by session id. Never put them in app.storage:
# NiceGUI writes that dict to disk in clear text.
_VISITOR_KEYS: dict[str, str] = {}


def _csv_path() -> Path:
    if CSV_PATH.exists():
        return CSV_PATH
    raise FileNotFoundError(f"Dataset not found: {CSV_PATH}")


def _dataset() -> pd.DataFrame:
    if _FRAME is None:
        raise RuntimeError("Dataset is not loaded.")
    return _FRAME


def _sid() -> str:
    sid = app.storage.user.get("sid")
    if not sid:
        sid = str(uuid.uuid4())
        app.storage.user["sid"] = sid
    return str(sid)


def _drop_stored_key() -> None:
    """Remove a fal key that an older build saved in NiceGUI's on-disk user storage."""
    app.storage.user.pop("fal_key", None)


def _session_key() -> str | None:
    """Key for this browser session, or the server key after demo unlock."""
    _drop_stored_key()
    personal = _VISITOR_KEYS.get(_sid(), "").strip()
    if personal:
        return personal
    if app.storage.user.get("demo_unlocked"):
        return (os.getenv("FAL_KEY") or "").strip() or None
    return None


def _storage_secret() -> str:
    secret = os.getenv("STORAGE_SECRET", "").strip()
    if secret.lower() in _BLOCKED_SECRETS or len(secret) < 16:
        raise SystemExit(
            "Refusing to start. Set STORAGE_SECRET in .env to a long random value.\n"
            '  python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    return secret


def _apply_filters(frame: pd.DataFrame, state: dict) -> pd.DataFrame:
    view = frame
    if state.get("pollutants"):
        view = view[view["nom_poll"].isin(state["pollutants"])]
    if state.get("stations"):
        view = view[view["nom_station"].isin(state["stations"])]
    if state.get("influences"):
        view = view[view["influence"].isin(state["influences"])]
    start = pd.to_datetime(state.get("start"))
    end = pd.to_datetime(state.get("end")) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    return view[(view["date"] >= start) & (view["date"] <= end)].copy()


def _clamp_date(value: str, earliest: date, latest: date) -> tuple[str, bool]:
    try:
        chosen = date.fromisoformat(value)
    except ValueError:
        return earliest.isoformat(), True
    if chosen < earliest:
        return earliest.isoformat(), True
    if chosen > latest:
        return latest.isoformat(), True
    return chosen.isoformat(), False


def _theme() -> None:
    ui.dark_mode().enable()
    ui.add_head_html(
        """
        <link rel="icon" href="/assets/cloud.svg" type="image/svg+xml">
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,560&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
        <style>
          body { font-family: Inter, sans-serif; background: #070b14; }
          .q-header { overflow: visible !important; }
          .hero-title { font-family: Fraunces, serif; letter-spacing: -0.03em; }
          .glass { background: rgba(15, 23, 42, 0.72); border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 20px; }
          .kpi { min-width: 160px; flex: 1 1 160px; }
          .nav-link { color: #cbd5e1; text-decoration: none; font-size: 14px; }
          .nav-drop { position: relative; display: flex; align-items: center; height: 100%; }
          .nav-menu {
            display: none; position: absolute; top: 100%; left: 0; min-width: 280px;
            padding: 8px; background: #0f172a; border: 1px solid rgba(148,163,184,0.28);
            border-radius: 14px; box-shadow: 0 18px 40px rgba(0,0,0,0.4); z-index: 80;
          }
          .nav-menu::before { content: ""; position: absolute; left: 0; right: 0; top: -14px; height: 14px; }
          .nav-drop:hover .nav-menu, .nav-drop:focus-within .nav-menu { display: flex; flex-direction: column; }
          .nav-menu a {
            color: #e2e8f0; text-decoration: none; padding: 9px 12px; border-radius: 8px; font-size: 14px;
          }
          .nav-menu a:hover, .lang-menu .q-btn:hover { background: rgba(8,145,178,0.28); }
          .lang-menu { min-width: 0; left: auto; right: 0; padding: 4px; }
          .lang-on { background: rgba(255,255,255,0.12); border-radius: 999px; }
          .chart-anchor { scroll-margin-top: 84px; }
          .chart-source { color: #94a3b8; font-size: 11px; padding: 0 12px 8px; }
          .fab { position: fixed; right: 28px; bottom: 28px; z-index: 60; }
          .fab-cloud {
            width: 68px; height: 68px; min-height: 68px; border-radius: 999px;
            background: #0891b2 !important; border: 1px solid rgba(255,255,255,0.4);
            box-shadow: 0 12px 28px rgba(8,145,178,0.45);
          }
          .site-footer {
            margin-top: 8px; padding: 16px 0 48px; border-top: 1px solid rgba(148,163,184,0.22);
            color: #94a3b8; display: flex; flex-direction: column; gap: 6px; font-size: 13px; line-height: 1.5;
          }
          .chat-panel { width: min(420px, 92vw); max-height: 70vh; }
          .chat-panel.glass { background: #0f172a; }
        </style>
        """
    )


def _navbar(lang: str, on_analyst) -> None:
    with ui.header().classes("items-center justify-between px-6 bg-slate-950/90"):
        ui.link(t(lang, "title"), "/").classes("text-white text-lg hero-title no-underline")
        with ui.row().classes("items-center gap-4"):
            ui.button(t(lang, "nav_analyst"), on_click=on_analyst).props(
                "flat dense no-caps color=white"
            ).classes("nav-link")
            with ui.element("div").classes("nav-drop"):
                ui.label(f"{t(lang, 'nav_charts')}  ▾").classes("nav-link cursor-pointer")
                with ui.element("div").classes("nav-menu"):
                    for key, title in charts.catalog(lang):
                        ui.link(title, f"/#chart-{key}")
            ui.link(t(lang, "nav_settings"), "/settings").classes("nav-link")
            _lang_switch(lang)


def _lang_switch(lang: str) -> None:
    options = (("en", "🇬🇧", "EN"), ("fr", "🇫🇷", "FR"))
    current = next(item for item in options if item[0] == lang)
    other = next(item for item in options if item[0] != lang)
    with ui.element("div").classes("nav-drop"):
        ui.label(f"{current[1]}  {current[2]}").classes("nav-link cursor-pointer lang-on px-2")
        with ui.element("div").classes("nav-menu lang-menu"):
            ui.button(
                f"{other[1]}  {other[2]}",
                on_click=lambda code=other[0]: _set_lang(code),
            ).props("flat dense no-caps color=white")


@ui.page("/")
def index() -> None:
    """Render the dashboard and the floating analyst."""
    lang = app.storage.user.get("lang", "en")
    _sid()
    _drop_stored_key()

    _theme()
    if not _MONGO_OK or _FRAME is None:
        _navbar(lang, on_analyst=_remember_analyst)
        with ui.column().classes("w-full min-h-screen items-center justify-center p-8"):
            ui.label(t(lang, "mongo_down")).classes("text-amber-300 mt-4")
        return

    if db.using_fallback():
        ui.label(t(lang, "mongo_fallback")).classes(
            "w-full bg-amber-900/80 text-amber-100 text-sm px-4 py-2"
        )

    frame = _dataset()
    pollutants = sorted(frame["nom_poll"].unique())
    stations = sorted(frame["nom_station"].unique())
    influences = sorted(frame["influence"].dropna().unique())
    min_day = frame["date"].min().date()
    max_day = frame["date"].max().date()
    state = {
        "pollutants": [],
        "stations": [],
        "influences": [],
        "start": min_day.isoformat(),
        "end": max_day.isoformat(),
    }
    listening = {"on": False}
    busy = {"on": False}
    think = {"phrase_timer": None, "dot_timer": None, "i": 0, "dots": 0, "phrase": ""}
    open_chat = {"fn": lambda: None}
    pending_chat = bool(app.storage.user.pop("open_chat", False))

    def influence_options() -> dict[str, str]:
        labels = INFLUENCE.get(lang, {})
        return {value: labels.get(value, value) for value in influences}

    _navbar(lang, on_analyst=lambda: open_chat["fn"]())
    with ui.column().classes("w-full max-w-7xl mx-auto p-6 gap-5"):
        with ui.column().classes("gap-1").props("id=overview"):
            ui.label(t(lang, "title")).classes("text-4xl text-white hero-title")
            ui.label(t(lang, "subtitle")).classes("text-slate-300 max-w-3xl")

        kpi_row = ui.row().classes("w-full gap-3 flex-wrap")

        with ui.column().classes("w-full glass p-4 gap-3"):
            with ui.row().classes("w-full gap-3 items-end"):
                poll_select = ui.select(
                    pollutants, multiple=True, value=[], label=t(lang, "pollutant")
                ).classes("min-w-48").props("use-chips")
                station_select = ui.select(
                    stations, multiple=True, value=[], label=t(lang, "station")
                ).classes("min-w-64 grow").props("use-chips")
                influence_select = ui.select(
                    influence_options(), multiple=True, value=[], label=t(lang, "influence")
                ).classes("min-w-48").props("use-chips")
                start_input = ui.input(t(lang, "from"), value=state["start"]).props(
                    f"type=date min={min_day.isoformat()} max={max_day.isoformat()}"
                )
                end_input = ui.input(t(lang, "to"), value=state["end"]).props(
                    f"type=date min={min_day.isoformat()} max={max_day.isoformat()}"
                )
            ui.label(t(lang, "filters_hint")).classes("text-xs text-slate-400")

        chart_grid = ui.column().classes("w-full gap-4").props("id=charts")
        _footer(lang, min_day, max_day)

    figures: dict[str, ui.plotly] = {}

    def render() -> None:
        start, start_moved = _clamp_date(start_input.value or min_day.isoformat(), min_day, max_day)
        end, end_moved = _clamp_date(end_input.value or max_day.isoformat(), min_day, max_day)
        if start > end:
            start, end = min_day.isoformat(), max_day.isoformat()
            start_moved = end_moved = True
        if start_moved or end_moved:
            start_input.value = start
            end_input.value = end
            ui.notify(t(lang, "date_clamped"))
        state["pollutants"] = list(poll_select.value or [])
        state["stations"] = list(station_select.value or [])
        state["influences"] = list(influence_select.value or [])
        state["start"] = start
        state["end"] = end
        view = _apply_filters(frame, state)
        summary = charts.kpi_summary(view)
        years = max(1, round((max_day - min_day).days / 365.25))
        kpi_row.clear()
        with kpi_row:
            _kpi(t(lang, "rows"), f"{summary['n_rows']:,}")
            _kpi(t(lang, "stations"), str(summary["n_stations"]))
            mean = "—" if summary["mean_value"] is None else f"{summary['mean_value']:.1f}"
            _kpi(t(lang, "mean"), f"{mean} {t(lang, 'unit')}")
            _kpi(t(lang, "span_label"), t(lang, "span_value").format(n=years))
            _source_card(lang)

        builders = [
            ("ts", charts.timeseries),
            ("share", charts.influence_share),
            ("heat", charts.heatmap),
            ("box", charts.box_by_influence),
            ("rank", charts.station_ranking),
        ]
        if not figures:
            chart_grid.clear()
            with chart_grid:
                for key, builder in builders:
                    with ui.card().classes("w-full glass p-2 chart-anchor").props(f"id=chart-{key}"):
                        figures[key] = ui.plotly(builder(view, lang)).classes("w-full h-96")
                        ui.label(t(lang, "chart_source")).classes("chart-source")
        else:
            for key, builder in builders:
                figures[key].update_figure(builder(view, lang))

    for control in (poll_select, station_select, influence_select, start_input, end_input):
        control.on_value_change(lambda: render())
    render()

    dialog = ui.dialog().props("position=bottom")
    with dialog, ui.card().classes("chat-panel glass text-white"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label(t(lang, "chat")).classes("text-lg font-semibold")
            ui.button(t(lang, "close"), on_click=dialog.close).props("flat dense")
        ui.label(t(lang, "chat_hint")).classes("text-xs text-slate-400")
        history = ui.column().classes("w-full gap-2 overflow-auto").style("max-height: 42vh")
        status = ui.label("").classes("text-sm text-cyan-200 min-h-6")
        with ui.row().classes("w-full items-center"):
            question = ui.input(placeholder=t(lang, "placeholder")).classes("grow")
            ui.button(t(lang, "send"), on_click=lambda: ask(question.value)).props("unelevated color=primary")
            voice_btn = ui.button(icon="mic", on_click=lambda: toggle_voice()).props("round color=secondary")

        def paint_history() -> None:
            history.clear()
            with history:
                for message in db.list_messages(app.storage.user["sid"]):
                    who = "You" if lang == "en" else "Vous"
                    if message["role"] != "user":
                        who = "Analyst"
                    bubble = "bg-cyan-900/40" if message["role"] == "assistant" else "bg-slate-800"
                    with ui.column().classes(f"w-full p-3 rounded-xl {bubble} gap-2"):
                        ui.label(who).classes("text-xs uppercase tracking-wide text-slate-400")
                        ui.label(message["content"]).classes("whitespace-pre-wrap")
                        if message["role"] == "assistant" and message["content"] in _SETUP_REPLIES:
                            ui.button(
                                t(lang, "open_settings"),
                                on_click=lambda: ui.navigate.to("/settings"),
                            ).props("unelevated no-caps dense color=primary").classes("self-start")
            # Keep the newest message in view: the history is a fixed-height box.
            ui.run_javascript(
                f"setTimeout(() => {{ const e = getHtmlElement({history.id}); if (e) e.scrollTo({{top: e.scrollHeight, behavior: 'smooth'}}); }}, 50)"
            )

        def start_thinking() -> None:
            phrases = THINKING.get(lang, THINKING["en"])
            think["i"] = 0
            think["dots"] = 0
            think["phrase"] = phrases[0]

            def next_phrase() -> None:
                think["i"] = (think["i"] + 1) % len(phrases)
                think["phrase"] = phrases[think["i"]]
                status.text = think["phrase"] + "." * (think["dots"] + 1)

            def next_dots() -> None:
                think["dots"] = (think["dots"] + 1) % 3
                status.text = think["phrase"] + "." * (think["dots"] + 1)

            if think["phrase_timer"] is None:
                think["phrase_timer"] = ui.timer(4.0, next_phrase)
                think["dot_timer"] = ui.timer(0.8, next_dots)
            else:
                think["phrase_timer"].activate()
                think["dot_timer"].activate()
            status.text = think["phrase"] + "."

        def stop_thinking() -> None:
            for key in ("phrase_timer", "dot_timer"):
                timer = think[key]
                if timer is not None:
                    timer.deactivate()
            status.text = ""

        async def ask(text: str) -> None:
            if busy["on"]:
                return
            cleaned = (text or "").strip()
            if not cleaned:
                return
            busy["on"] = True
            question.value = ""
            db.append_message(app.storage.user["sid"], "user", cleaned, lang)
            paint_history()
            key = _session_key()
            if not key:
                db.append_message(app.storage.user["sid"], "assistant", t(lang, "need_key"), lang)
                paint_history()
                busy["on"] = False
                return
            start_thinking()
            try:
                view = _apply_filters(frame, state)
                if view.empty:
                    reply = t(lang, "no_data")
                    audio_url = None
                else:
                    reply = await run.io_bound(answer_question, view, cleaned, lang, key)
                    audio_url = None
                    try:
                        audio_url = await run.io_bound(synthesize_speech, reply, lang, key)
                    except Exception:
                        audio_url = None
                db.append_message(app.storage.user["sid"], "assistant", reply, lang, audio_url)
                paint_history()
                if audio_url:
                    # Fire and forget: waiting on play() timed out whenever the browser delayed or blocked playback.
                    ui.run_javascript(f"new Audio({json.dumps(audio_url)}).play().catch(() => {{}})")
            finally:
                stop_thinking()
                busy["on"] = False

        async def toggle_voice() -> None:
            if busy["on"]:
                return
            if not listening["on"]:
                listening["on"] = True
                voice_btn.props("color=negative")
                status.text = t(lang, "listening")
                await ui.run_javascript(
                    """
                    window.__chunks = [];
                    const stream = await navigator.mediaDevices.getUserMedia({audio: true});
                    window.__stream = stream;
                    const rec = new MediaRecorder(stream);
                    window.__rec = rec;
                    rec.ondataavailable = (event) => { if (event.data && event.data.size) window.__chunks.push(event.data); };
                    rec.start();
                    """
                )
                return

            listening["on"] = False
            voice_btn.props("color=secondary")
            encoded = await ui.run_javascript(
                """
                const rec = window.__rec;
                const done = new Promise((resolve) => {
                  rec.onstop = async () => {
                    const blob = new Blob(window.__chunks, {type: rec.mimeType || 'audio/webm'});
                    const bytes = new Uint8Array(await blob.arrayBuffer());
                    let binary = '';
                    const size = 0x8000;
                    for (let i = 0; i < bytes.length; i += size) {
                      binary += String.fromCharCode(...bytes.subarray(i, i + size));
                    }
                    resolve(btoa(binary));
                  };
                });
                rec.stop();
                window.__stream.getTracks().forEach((track) => track.stop());
                return await done;
                """,
                timeout=60,
            )
            audio_dir = ROOT / "audios"
            audio_dir.mkdir(exist_ok=True)
            audio_path = audio_dir / f"web-{uuid.uuid4().hex}.webm"
            audio_path.write_bytes(base64.b64decode(encoded))
            key = _session_key()
            if not key:
                db.append_message(app.storage.user["sid"], "assistant", t(lang, "need_key"), lang)
                paint_history()
                status.text = ""
                return
            start_thinking()
            try:
                transcript = await run.io_bound(transcribe_audio, str(audio_path), lang, key)
            finally:
                stop_thinking()
            await ask(transcript)

        question.on("keydown.enter", lambda: ask(question.value))
        paint_history()

    open_chat["fn"] = dialog.open
    if pending_chat:
        dialog.open()

    with ui.element("div").classes("fab"):
        with ui.button(on_click=dialog.open).props("round unelevated").classes("fab-cloud") as fab:
            ui.html(_CLOUD.format(size=36), sanitize=False)
        fab.tooltip(t(lang, "chat"))


@ui.page("/settings")
def settings() -> None:
    """Let a visitor store their own key, or unlock the server demo key."""
    lang = app.storage.user.get("lang", "en")
    _sid()
    _drop_stored_key()
    _theme()
    _navbar(lang, on_analyst=_remember_analyst)
    with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-4"):
        ui.label(t(lang, "settings_title")).classes("text-3xl text-white hero-title")
        ui.label(t(lang, "settings_body")).classes("text-slate-300")
        status = ui.label(_access_label(lang)).classes("text-cyan-200")

        key_input = ui.input(t(lang, "your_key"), password=True, password_toggle_button=True).classes("w-full")
        ui.button(t(lang, "save_key"), on_click=lambda: _save_key(key_input, status, lang)).props("unelevated")

        password = ui.input(t(lang, "demo_password"), password=True, password_toggle_button=True).classes("w-full")
        ui.button(t(lang, "unlock_demo"), on_click=lambda: _unlock(password, status, lang)).props("outline")
        ui.button(t(lang, "clear_access"), on_click=lambda: _clear_access(status, lang)).props("flat")


def _access_label(lang: str) -> str:
    if _VISITOR_KEYS.get(_sid(), "").strip():
        return t(lang, "key_saved")
    if app.storage.user.get("demo_unlocked"):
        return t(lang, "demo_on")
    return t(lang, "no_access")


def _save_key(key_input, status, lang: str) -> None:
    value = (key_input.value or "").strip()
    if len(value) < 12:
        return
    _drop_stored_key()
    _VISITOR_KEYS[_sid()] = value
    key_input.value = ""
    status.text = t(lang, "key_saved")
    ui.notify(t(lang, "key_saved"))


def _unlock(password, status, lang: str) -> None:
    expected = os.getenv("DEMO_PASSWORD", "")
    given = password.value or ""
    if expected and hmac.compare_digest(given, expected):
        app.storage.user["demo_unlocked"] = True
        password.value = ""
        status.text = t(lang, "demo_on")
        ui.notify(t(lang, "demo_on"))
        return
    ui.notify(t(lang, "bad_password"))


def _clear_access(status, lang: str) -> None:
    _drop_stored_key()
    _VISITOR_KEYS.pop(_sid(), None)
    app.storage.user["demo_unlocked"] = False
    status.text = t(lang, "access_cleared")
    ui.notify(t(lang, "access_cleared"))


_CLOUD = (
    '<svg viewBox="0 0 64 64" width="{size}" height="{size}" aria-hidden="true">'
    '<path fill="#ffffff" d="M48 42H24.2a9.2 9.2 0 0 1-1.1-18.3 12 12 0 0 1 22.6-2.6A8.2 8.2 0 0 1 48 42z"/>'
    "</svg>"
)
_SETUP_REPLIES = {STRINGS["en"]["need_key"], STRINGS["fr"]["need_key"]}
_SOURCE_URL = "https://www.atmo-occitanie.org/"


def _kpi(label: str, value: str, detail: str | None = None) -> None:
    with ui.column().classes("glass kpi p-4 gap-1"):
        ui.label(label).classes("text-xs uppercase tracking-wide text-slate-400")
        ui.label(value).classes("text-xl text-white font-semibold")
        if detail:
            ui.label(detail).classes("text-xs text-slate-400")


def _source_card(lang: str) -> None:
    with ui.column().classes("glass kpi p-4 gap-1"):
        ui.label(t(lang, "source_label")).classes("text-xs uppercase tracking-wide text-slate-400")
        ui.link(t(lang, "source_name"), _SOURCE_URL, new_tab=True).classes(
            "text-xl text-white font-semibold no-underline"
        )


def _footer(lang: str, start: date, end: date) -> None:
    with ui.element("footer").classes("site-footer"):
        ui.label(t(lang, "title")).classes("text-white hero-title text-lg")
        ui.label(
            t(lang, "footer_lead").format(start=f"{start:%d/%m/%Y}", end=f"{end:%d/%m/%Y}")
        ).classes("max-w-3xl")
        with ui.row().classes("items-center gap-1"):
            ui.label(t(lang, "footer_source"))
            ui.link(t(lang, "source_name"), _SOURCE_URL, new_tab=True).classes("text-cyan-300")
        ui.label(t(lang, "footer")).classes("max-w-3xl")
        ui.label(t(lang, "credit")).classes("text-slate-500")


def _remember_analyst() -> None:
    app.storage.user["open_chat"] = True
    ui.navigate.to("/")


def _set_lang(lang: str) -> None:
    app.storage.user["lang"] = lang or "en"
    ui.navigate.reload()


def _boot() -> None:
    global _FRAME, _MONGO_OK
    _MONGO_OK = db.ping()
    if not _MONGO_OK:
        return
    db.ensure_seeded(_csv_path())
    _FRAME = db.load_dataframe()


app.on_startup(_boot)

if __name__ == "__main__":
    ui.run(
        title="Toulouse Air Intelligence",
        host="127.0.0.1",
        port=int(os.getenv("PORT", "8080")),
        reload=False,
        favicon=str(ROOT / "assets" / "cloud.svg"),
        storage_secret=_storage_secret(),
    )
