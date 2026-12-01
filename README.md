# Toulouse Air Intelligence

A local dashboard for the public air-quality measurements of Toulouse. Filters and five charts sit next to an analyst you can type or talk to, in English or in French. The analyst answers by writing pandas code and running it on the rows currently on screen, so every figure comes from the dataset.

This is a personal project. It is meant to run on your own machine. It is not a hosted service, and it should not be exposed to the internet. See [Security](#security) before you start.

Walkthrough: [YouTube](https://www.youtube.com/watch?v=IaG4BpGzqzw) · Case study: [itsmbfranco.dev](https://itsmbfranco.dev/projects/air-quality-agent)

## What you can do

- Filter by pollutant, station, monitoring context and dates. An empty filter means the whole dataset.
- Read five charts: weekly concentrations, monthly levels by monitoring context, a station-by-pollutant heatmap, distributions, and a ranking of stations for one pollutant.
- Ask a question in plain English or French. The agent writes the pandas that answers it.
- Ask by voice. Whisper transcribes the question. Kokoro reads the answer aloud.
- Keep the project key on the server. A visitor can use their own fal.ai key for that process, or unlock a demo that spends the server key.

## Security

Read this before you copy `.env.example` or run the app.

- There is no API key in this repository. Put yours in `.env`, which is gitignored.
- `FAL_KEY` stays in the server environment. The page never renders it.
- A visitor key is held in the memory of this process, keyed by session id. It is not written to disk. It is gone when the process stops. Opening Settings, or loading the dashboard, also deletes any key an older build had saved in NiceGUI's on-disk storage.
- `DEMO_PASSWORD` is the door to your fal.ai bill. Anyone who knows it spends your credit. Leave it empty to disable the demo unlock. The comparison uses `hmac.compare_digest`.
- `STORAGE_SECRET` signs the session cookie. The process refuses to start if it is missing, shorter than 16 characters, or one of the old placeholders (`change-me`, `toulouse-air-dev-secret`).
- The analyst runs model-written Python inside the server process. That is how the numbers stay tied to the data, and it is also remote code execution if a stranger can reach the app. `python -m app.main` binds to `127.0.0.1` only. Do not put this process, or the MongoDB port, on a public network.
- Docker Compose publishes MongoDB on `127.0.0.1:27017` with no authentication. That is for a local database and nothing else.
- Generated audio under `audios/` and NiceGUI's `.nicegui/` folder are gitignored. Do not commit them.

More detail is in [SECURITY.md](SECURITY.md).

## Dataset

The measurements come from [Atmo Occitanie](https://www.atmo-occitanie.org/), the air-quality observatory for the region. The snapshot in `data/qualidade_ar_toulouse.csv` runs from 23 August 2022 through 12 October 2026: about 51,000 daily readings, 10 stations and six pollutants (NO, NO2, NOX, O3, PM10, PM2.5).

`influence` is the monitoring context (traffic, urban background, industrial), not a chemical source. The series starts on 23 August 2022. There is no 2013 data in this file.

The CSV is a copy of their open data, kept in the repo so the project runs without another download. Atmo Occitanie's terms apply to the measurements. This project's code is under the MIT license below, which does not replace those terms.

| Column | Meaning |
| --- | --- |
| `date` | Day of the reading |
| `nom_station` | Station name |
| `code_station` | Station code |
| `typologie` | Station type |
| `influence` | `Trafic`, `Fond` or `Industrielle` |
| `nom_poll` | Pollutant |
| `valeur` | Concentration |
| `unite` | Unit, µg/m³ |
| `statut_valid` | Validation status |
| `nom_com` | Municipality |
| `nom_dept` | Department |

## Requirements

- Python 3.12
- MongoDB, only for the web app (Homebrew or Docker)
- [ffmpeg](https://ffmpeg.org/) on the machine, for the local voice loop
- A [fal.ai](https://fal.ai) API key for the analyst, Whisper and Kokoro

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Paste the printed value into `STORAGE_SECRET`. Fill in `FAL_KEY`. Leave `DEMO_PASSWORD` empty unless you want a demo unlock, and if you do, pick a password you have not used anywhere else.

Start MongoDB one of these ways:

```bash
brew services start mongodb-community
```

```bash
docker compose up -d
```

If neither is reachable, the web app falls back to an in-memory database. Measurements and chat then disappear when the process stops.

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `FAL_KEY` | For the analyst and voice | fal.ai key. Never commit it. |
| `STORAGE_SECRET` | Yes, to boot the web app | Signs the session cookie. Long random string. |
| `DEMO_PASSWORD` | No | Unlocks the server key for this browser. Empty disables it. |
| `MONGODB_URI` | No | Defaults to `mongodb://127.0.0.1:27017`. |
| `PORT` | No | Defaults to `8080`. The host stays `127.0.0.1`. |

## Run the dashboard

```bash
python -m app.main
```

Open http://127.0.0.1:8080.

The analyst is the cloud button at the bottom right, and the Analyst item in the navbar. Enter sends a message. Spoken replies play in the browser. Charts work with no key. Questions need a visitor key or the demo unlock.

In **Settings**, a visitor saves their own fal.ai key for this process, or types `DEMO_PASSWORD` so the process uses `FAL_KEY`. The server key is not sent to the browser.

## Run the local voice loop

```bash
python talking_llm.py
```

- `Cmd+L` starts and stops recording
- `Esc` exits

This script speaks Portuguese and reads the same CSV. It uses `FAL_KEY` from the environment and ignores the dashboard Settings page. macOS needs Accessibility permission for the terminal, because the hotkey uses `pynput`.

`df_agent.py` is the same pandas agent without the microphone. Run it as a script:

```bash
python df_agent.py
```

## How a question is answered

1. The filters decide which rows are on screen. Empty filters keep the full file.
2. The question goes to the pandas agent with that frame.
3. The agent calls `openai/gpt-4o-mini` through fal.ai OpenRouter, writes pandas, and runs it. Tool calling is required. The older OpenAI functions API is rejected by that route.
4. The reply comes back in the language selected in the navbar, and can be read aloud.
5. The question and the answer are stored in MongoDB. The visitor key is not.

A spoken question takes a different first step: the browser records it, fal Whisper transcribes it, then the same agent answers and Kokoro speaks the reply.

## Layout

```text
app/                 web package (UI, charts, MongoDB, agent, speech)
  main.py            dashboard, settings, session keys
  services.py        pandas agent, Whisper, Kokoro
  charts.py          the five Plotly charts
  db.py              MongoDB, with an in-memory fallback
  i18n.py            English and French copy
assets/              cloud icon
data/                qualidade_ar_toulouse.csv
audios/              generated recordings (gitignored)
fal_config.py        shared fal.ai chat client
talking_llm.py       microphone loop
df_agent.py          interactive pandas agent
docker-compose.yml   local MongoDB on 127.0.0.1
SECURITY.md
```

## Stack

Python, NiceGUI, Plotly, pandas, LangChain's pandas dataframe agent, GPT-4o mini via fal.ai OpenRouter, Whisper and Kokoro on fal.ai, MongoDB, Docker.

## Limits

- Answers are only as good as the code the model writes. The number is computed from the frame, which you can check, but a badly written query can still answer the wrong question.
- The agent has no sandbox. Treat every question as code running on your machine.
- Voice in the browser is English and French. The microphone script is Portuguese.
- Restart the process after code changes. NiceGUI is started with `reload=False`.

## License

The code is [MIT](LICENSE). The measurements remain under the terms set by Atmo Occitanie.
