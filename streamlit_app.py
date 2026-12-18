"""NahaLabs Voice, the voice employee, as a public page you can talk to.

Press record, speak Sesotho, hear Sesotho back. The audio goes through the same pipeline as
WhatsApp: ffmpeg normalise -> real Sesotho ASR -> provider chain (Groq first) -> real Sesotho TTS.

This file is presentation only. The speech pipeline, the model providers and the knowledge base
are unchanged; ui_voice.py holds the styling.
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ui_voice as ui

st.set_page_config(page_title="NahaLabs Voice", page_icon="", layout="wide",
                   initial_sidebar_state="collapsed")


@st.cache_resource(show_spinner=False)
def models():
    from app.providers.registry import get_asr_provider, get_tts_provider

    return get_asr_provider(), get_tts_provider()


@st.cache_resource(show_spinner=False)
def business():
    from sqlalchemy import select

    from app.db import session as dbsession
    from app.db.models import Base, Organization

    dbsession.configure(os.environ.get("DATABASE_URL", "sqlite:///./data/voice.db"))
    Base.metadata.create_all(dbsession.get_engine())
    with dbsession.session_scope() as db:
        org = db.scalar(select(Organization).order_by(Organization.created_at))
        if org is None:
            from scripts.seed_voice import seed

            seed(db)
            org = db.scalar(select(Organization).order_by(Organization.created_at))
        return org.id, org.name


def chain():
    from app.providers.llm_chain import build_chain
    from app.providers.registry import configured_keys

    keys = configured_keys()
    if not any(keys[k] for k in ("groq", "google", "openrouter")):
        return None
    return build_chain(keys)


def context_for(org_id: str):
    from app.db import session as dbsession
    from app.knowledge import context as knowledge

    def build(query: str):
        with dbsession.session_scope() as db:
            return knowledge.build(db, org_id, query)

    return build


dark = bool(st.session_state.get("dark", False))
org_id, org_name = business()
llm = chain()
ui.render_head(dark, org_name)

turn = st.session_state.get("turn")
if turn is not None:
    ui.render_answered_css()

left, right = st.columns([1, 1], gap="large")
with left:
    with st.container(key="stage"):
        if turn is not None:
            ui.render_again_label()
        ui.render_stage(prompt=turn is None)
        with st.container(key="mic"):
            rec = ui.recorder(size=48 if turn is not None else 148, key="rec")
        ui.render_hint(show=turn is None)

if llm is None:
    with right:
        st.markdown('<p class="nl-meta">This page has no language model configured, so it cannot '
                    "answer yet.</p>", unsafe_allow_html=True)

fresh = False
audio_bytes = None
suffix = ".webm"
rec_error = None
if isinstance(rec, dict):
    if rec.get("error"):
        rec_error = rec["error"]
    elif rec.get("audio"):
        stamp = rec.get("id")
        if st.session_state.get("turn_stamp") != stamp:
            fresh = True
            audio_bytes = base64.b64decode(rec["audio"])
            mime = rec.get("mime") or ""
            suffix = ".mp4" if "mp4" in mime else (".ogg" if "ogg" in mime else ".webm")

if rec_error and turn is None:
    with right:
        st.markdown('<p class="nl-meta">The microphone could not be opened. Check the browser '
                    "permission for this page and try again.</p>", unsafe_allow_html=True)

STAGE_LABEL = {
    "loading": "Re hlophisa lentsoe · Waking the voice",
    "listening": "Re mamela · Listening",
    "thinking": "Re nahana · Thinking",
    "speaking": "Re bua · Speaking",
}
STAGE_LINE = {
    "loading": "Ke ntse ke hlophisa lentsoe la ka.",
    "listening": "Kea u mamela.",
    "thinking": "Ke ntse ke nahana ka karabo.",
    "speaking": "Ke ntse ke bua.",
}


class _Staged:
    """Pass-through wrapper that reports which stage of the turn is running.

    The pipeline is untouched: this only says "thinking" just before the model is asked,
    and "speaking" just before the voice is asked, so the screen never sits on one label.
    """

    def __init__(self, inner, stage, stage_name):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_stage", stage)
        object.__setattr__(self, "_stage_name", stage_name)

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def transcribe(self, *a, **k):
        self._stage["s"] = "thinking"
        return self._inner.transcribe(*a, **k)

    def complete(self, *a, **k):
        self._stage["s"] = "speaking"
        return self._inner.complete(*a, **k)

    def synthesize(self, *a, **k):
        self._stage["s"] = "speaking"
        return self._inner.synthesize(*a, **k)


if fresh:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        path = Path(tmp.name)

    stage = {"s": "loading"}
    out: dict = {}

    def _work():
        try:
            asr, tts = models()
            from app.pipeline.turn import run_turn

            stage["s"] = "listening"
            out["result"] = run_turn(
                path,
                workdir=Path(tempfile.mkdtemp()),
                asr=_Staged(asr, stage, "asr"),
                tts=_Staged(tts, stage, "tts"),
                llm=_Staged(llm, stage, "llm"),
                context_fn=context_for(org_id),
            )
        except Exception as exc:  # shown on the page instead of a frozen label
            out["error"] = exc

    with right:
        slot = st.empty()
    started = time.time()
    worker = threading.Thread(target=_work, daemon=True)
    worker.start()
    while worker.is_alive():
        key = stage["s"]
        waited = int(time.time() - started)
        with slot.container():
            # The number is the real time this turn has been running, not a made-up bar.
            ui.render_status(f"{STAGE_LABEL.get(key, STAGE_LABEL['thinking'])} · {waited}s")
            st.markdown(
                '<p class="nl-meta" style="margin-top:-6px">'
                + STAGE_LINE.get(key, STAGE_LINE["thinking"])
                + "</p>",
                unsafe_allow_html=True,
            )
        time.sleep(0.4)
    worker.join()
    slot.empty()

    if out.get("error") is not None:
        with right:
            ui.render_status("Ho na le bothata · The turn could not finish. Please try again.")
    else:
        st.session_state["turn"] = out["result"]
        st.session_state["turn_stamp"] = stamp
        st.rerun()

if turn is not None:
    with right:
        ui.render_turn(turn.transcript, turn.reply_text)
        with st.container(key="reply"):
            st.audio(turn.reply_wav.read_bytes(), format="audio/wav")
        ui.render_meta(org_name, len(turn.sources),
                       float(turn.asr.latency_s + turn.llm.latency_s + turn.tts.latency_s),
                       turn.warnings)

ui.render_footer()
