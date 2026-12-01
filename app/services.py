"""Pandas agent and fal.ai speech services."""

from __future__ import annotations

import sys
from pathlib import Path

import fal_client

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fal_config import make_chat_openai  # noqa: E402

_PREFIX = {
    "en": (
        "You are Toulouse Air Intelligence. Answer ONLY from the pandas dataframe `df` "
        "(Toulouse air quality). Columns: date, nom_station, influence "
        "(Trafic=traffic, Fond=background, Industrielle=industrial), nom_poll, valeur in µg/m³. "
        "The series starts on 2022-08-23. Do not invent 2013 data. Be concise. Reply in English."
    ),
    "fr": (
        "Tu es Toulouse Air Intelligence. Réponds UNIQUEMENT à partir du dataframe pandas `df` "
        "(qualité de l'air à Toulouse). Colonnes : date, nom_station, influence "
        "(Trafic, Fond, Industrielle), nom_poll, valeur en µg/m³. "
        "La série commence le 2022-08-23. N'invente pas de données de 2013. Sois concis. Réponds en français."
    ),
}

_VOICES = {
    "en": ("fal-ai/kokoro/american-english", "af_heart"),
    "fr": ("fal-ai/kokoro/french", "ff_siwis"),
}


def _fal(api_key: str | None):
    return fal_client.SyncClient(key=api_key) if api_key else fal_client.SyncClient()


def answer_question(df, question: str, lang: str, api_key: str | None = None) -> str:
    """Ask the pandas agent about the filtered frame."""
    from langchain_experimental.agents import create_pandas_dataframe_agent

    try:
        agent = create_pandas_dataframe_agent(
            make_chat_openai(api_key=api_key),
            df,
            verbose=False,
            agent_type="tool-calling",
            prefix=_PREFIX.get(lang, _PREFIX["en"]),
        )
        result = agent.invoke({"input": question})
        return str(result.get("output", result))
    except Exception as exc:
        if lang == "fr":
            return f"L'analyste n'a pas pu répondre : {exc}"
        return f"The analyst could not answer: {exc}"


def transcribe_audio(path: str, lang: str, api_key: str | None = None) -> str:
    """Transcribe a local audio file with fal Whisper."""
    client = _fal(api_key)
    audio_url = client.upload_file(path)
    result = client.subscribe(
        "fal-ai/whisper",
        arguments={
            "audio_url": audio_url,
            "task": "transcribe",
            "language": "en" if lang == "en" else "fr",
        },
    )
    return str(result.get("text", "")).strip()


def synthesize_speech(text: str, lang: str, api_key: str | None = None) -> str:
    """Return a fal.ai audio URL for the reply."""
    client = _fal(api_key)
    endpoint, voice = _VOICES.get(lang, _VOICES["en"])
    try:
        result = client.subscribe(endpoint, arguments={"prompt": text, "voice": voice})
    except Exception:
        result = client.subscribe(endpoint, arguments={"prompt": text})
    return result["audio"]["url"]
