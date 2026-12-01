"""Voice assistant pipeline powered by fal.ai.

Flow:
  1. Hotkey starts/stops microphone recording
  2. Whisper transcribes audio to Portuguese text
  3. An LLM answers from the transcribed text
  4. TTS converts the reply back to speech
"""

from dotenv import load_dotenv, find_dotenv
from pynput import keyboard
from openai import OpenAI
import fal_client
import sounddevice as sd
import numpy as np
import os
import wave
import soundfile as sf
import io
import urllib.request
import whisper
import pandas as pd
from langchain_experimental.agents import create_pandas_dataframe_agent
from langchain_openai import ChatOpenAI
from queue import Queue
import re
import subprocess
import sys
import threading
import time


load_dotenv(find_dotenv())

FAL_OPENROUTER_BASE = "https://fal.run/openrouter/router/openai/v1"


def _fal_headers() -> dict[str, str]:
    key = (os.getenv("FAL_KEY") or "").strip()
    if not key:
        raise RuntimeError("FAL_KEY is missing. Add it to .env (see .env.example).")
    return {"Authorization": f"Key {key}"}


def transcribe(audio_path: str) -> str:
    """Transcribe a local audio file to Portuguese text via fal Whisper."""
    audio_url = fal_client.upload_file(audio_path)
    result = fal_client.subscribe(
        "fal-ai/whisper",
        arguments={
            "audio_url": audio_url,
            "task": "transcribe",
            "language": "pt",
        },
    )
    return result["text"]


def ask_llm(text: str) -> str:
    """Send text to the LLM and return its reply."""
    client = OpenAI(
        base_url=FAL_OPENROUTER_BASE,
        api_key="not-needed",
        default_headers=_fal_headers(),
    )
    response = client.chat.completions.create(
        model="openai/gpt-4o-mini",
        messages=[{"role": "user", "content": text}],
    )
    return response.choices[0].message.content


def speak(text: str, voice: str = "pf_dora") -> str:
    """Convert text to speech (Kokoro PT-BR) and return the audio URL."""
    result = fal_client.subscribe(
        "fal-ai/kokoro/brazilian-portuguese",
        arguments={"prompt": text, "voice": voice},
    )
    return result["audio"]["url"]


def play_audio_bytes(audio_bytes: bytes) -> None:
    """Play WAV bytes (afplay on macOS is more reliable than sounddevice in some terminals)."""
    os.makedirs("audios", exist_ok=True)
    path = os.path.join("audios", "tts_last.wav")
    with open(path, "wb") as f:
        f.write(audio_bytes)

    if sys.platform == "darwin":
        subprocess.run(["afplay", path], check=True)
        return

    with sf.SoundFile(path, "r") as sound_file:
        data = sound_file.read(dtype="float32")
        sd.play(data, sound_file.samplerate)
        sd.wait()


#Records voice via a global hotkey and orchestrates the full pipeline
class TalkingLLM:
    def __init__(self, model="openai/gpt-4o-mini", whisper_size: str = "base"):
        self.is_recording = False
        self.audio_data = []
        self.samplerate = 44100
        self.channels = 1
        self.dtype = "int16"
        self.whisper = whisper.load_model(whisper_size)
        self.llm = ChatOpenAI(
            model=model,
            api_key="not-needed",
            base_url=FAL_OPENROUTER_BASE,
            default_headers=_fal_headers(),
        )
        self.llm_queue = Queue()
        self.agent = None
        self.create_agent()

    #Toggle recording: start capturing, or stop and save the WAV.
    def start_or_stop_recording(self):
        if self.is_recording:
            self.is_recording = False
            print("Stopping recording...")
            self.save_and_transcribe()
            self.audio_data = []
        else:
            print("Starting recording... (Cmd+L again to stop)")
            self.audio_data = []
            self.is_recording = True
    
    def create_agent(self):
        agent_prompt_prefix = (
            "Você se chama Marcelo e analisa o dataframe pandas `df` "
            "(qualidade do ar em Toulouse). Responda em português, de forma clara e objetiva."
        )
        dataset = os.path.join(os.path.dirname(__file__), "data", "qualidade_ar_toulouse.csv")
        df = pd.read_csv(dataset)
        self.agent = create_pandas_dataframe_agent(
            self.llm,
            df,
            verbose=True,
            agent_type="tool-calling",
            prefix=agent_prompt_prefix,
        )


    #Write buffered samples to temp.wav (transcription comes next).
    def save_and_transcribe(self):
        #Save the recording to a temporary WAV file.
        print("Saving the recording...")
        if not self.audio_data:
            print("No audio recorded. Returning.")
            return

        #Create the audios directory if it doesn't exist.
        os.makedirs("audios", exist_ok=True) 
        filename = os.path.join("audios", "temp.wav")
        if os.path.exists(filename):
            os.remove(filename)

        #Concatenate all audio chunks into a single array.
        audio = np.concatenate(self.audio_data, axis=0)
        with wave.open(filename, "wb") as wav_file:
            wav_file.setnchannels(self.channels)
            wav_file.setsampwidth(2)  # int16 = 2 bytes
            wav_file.setframerate(self.samplerate)
            wav_file.writeframes(audio.tobytes())

        duration = len(audio) / self.samplerate
        print(f"Audio saved to {filename} ({duration:.1f}s)")

        print("Transcrevendo...")
        result = self.whisper.transcribe(filename, fp16=False, language="pt")
        print("Usuário:", result["text"].strip())

        user_text = result["text"].strip()
        response = self.agent.invoke({"input": user_text})
        answer = response["output"]
        print("Resposta da IA:", answer)
        for sentence in re.split(r"(?<=[.!?])\s+", answer):
            if sentence.strip():
                self.llm_queue.put(sentence.strip())

    def convert_and_play(self):
        while True:
            phrase = self.llm_queue.get().strip()
            if not phrase:
                continue

            print("TTS:", phrase)
            try:
                audio_url = speak(phrase)
                with urllib.request.urlopen(audio_url) as resp:
                    play_audio_bytes(resp.read())
                print("Áudio reproduzido.")
            except Exception as exc:
                print("Erro no TTS:", exc)

    #Open the mic stream; Cmd+L toggles recording, Esc exits.
    def run(self):
        t1 = threading.Thread(target=self.convert_and_play, daemon=True)
        t1.start()
        print("I'm running — Cmd+L to record/stop, Esc to exit")
        print("Aguarde o áudio terminar antes de gravar de novo.")

        #Append mic chunks while recording is active.
        def callback(indata, frames, time, status):
            if self.is_recording:
                self.audio_data.append(indata.copy())

        with sd.InputStream(
            samplerate=self.samplerate,
            channels=self.channels,
            dtype=self.dtype,
            callback=callback,
        ) as stream:
            def on_activate():
                self.start_or_stop_recording()

            hotkey = keyboard.HotKey(
                keyboard.HotKey.parse("<cmd>+l"),
                on_activate,
            )

            def on_press(key):
                if key == keyboard.Key.esc:
                    print("Exiting...")
                    return False  # stops the listener and frees the terminal
                hotkey.press(l.canonical(key))

            def on_release(key):
                hotkey.release(l.canonical(key))

            with keyboard.Listener(
                on_press=on_press,
                on_release=on_release,
            ) as l:
                l.join()


if __name__ == "__main__":
    talking_llm = TalkingLLM()
    talking_llm.run()
