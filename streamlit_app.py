"""NahaLabs Voice, the voice employee, as a public page you can talk to.

Press record, speak Sesotho, hear Sesotho back. The audio goes through the same pipeline as
WhatsApp: ffmpeg normalise -> real Sesotho ASR -> provider chain (Groq first) -> real Sesotho TTS.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

st.set_page_config(page_title="NahaLabs Voice", page_icon="🎙️", layout="centered")


@st.cache_resource(show_spinner="Loading the Sesotho speech models, about a minute the first time...")
def models():
    from app.providers.registry import get_asr_provider, get_tts_provider

    return get_asr_provider(), get_tts_provider()


@st.cache_resource(show_spinner="Opening the business records...")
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


st.title("NahaLabs Voice")
st.caption("Your business can speak your customer's language.")

org_id, org_name = business()
llm = chain()
if llm is None:
    st.warning("No language-model key is configured on this host, so no answer can be produced.")
else:
    st.caption(f"Answering as {org_name}, from that business's own hours, prices and documents.")

audio = st.audio_input("Bulela, o bue Sesotho. Press the microphone and speak.")
if audio is not None:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp.write(audio.getvalue())
        path = Path(tmp.name)
    asr, tts = models()
    with st.spinner("Listening, thinking, speaking..."):
        from app.pipeline.turn import run_turn

        result = run_turn(path, workdir=Path(tempfile.mkdtemp()), asr=asr, tts=tts, llm=llm,
                          context_fn=context_for(org_id))
    st.markdown("**What was heard**")
    st.write(result.transcript or "(nothing recognised)")
    st.markdown("**The answer, in Sesotho**")
    st.write(result.reply_text)
    st.audio(result.reply_voice.read_bytes(), format="audio/ogg")
    st.caption(
        f"answered by {result.llm.answered_by} · fallback {result.llm.fallback_used} · "
        f"{len(result.sources)} knowledge sources · ASR {result.asr.latency_s}s · "
        f"LLM {result.llm.latency_s}s · TTS {result.tts.latency_s}s"
    )
    for warning in result.warnings:
        st.info(warning)
