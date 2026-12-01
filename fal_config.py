# fal_config.py
import os
from dotenv import load_dotenv, find_dotenv
from langchain_openai import ChatOpenAI

load_dotenv(find_dotenv())

FAL_OPENROUTER_BASE = "https://fal.run/openrouter/router/openai/v1"


def fal_api_key(explicit: str | None = None) -> str:
    """Return a fal.ai key from the caller or from FAL_KEY. Never log the value."""
    key = (explicit or os.getenv("FAL_KEY") or "").strip()
    if not key:
        raise RuntimeError("FAL_KEY is missing. Add it to .env (see .env.example).")
    return key


def fal_auth_headers(explicit: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Key {fal_api_key(explicit)}"}


def make_chat_openai(model="openai/gpt-4o-mini", api_key: str | None = None) -> ChatOpenAI:
    return ChatOpenAI(
        model=model,
        api_key="not-needed",
        base_url=FAL_OPENROUTER_BASE,
        default_headers=fal_auth_headers(api_key),
    )