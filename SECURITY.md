# Security

This project is a local tool. The safe way to run it is on your own computer, bound to localhost, with secrets only in `.env`.

## Reporting a problem

Open a private security advisory on this repository, or email the address on [itsmbfranco.dev](https://itsmbfranco.dev). Please do not file a public issue that includes a key, a password or a session cookie.

## Secrets

| Secret | Where it lives | What goes wrong if it leaks |
| --- | --- | --- |
| `FAL_KEY` | Server environment only | Someone spends your fal.ai credit. |
| `DEMO_PASSWORD` | Server environment only | Same thing: it unlocks `FAL_KEY` for that browser. |
| `STORAGE_SECRET` | Server environment only | Session cookies can be forged. |
| A visitor's fal.ai key | Process memory, for that session id | It can be used until the process stops. |

The repository ships placeholders in `.env.example` and nothing else. `.env`, `.venv/`, `audios/` and `.nicegui/` are gitignored.

The web process exits on startup when `STORAGE_SECRET` is missing, shorter than 16 characters, or equal to `change-me` or `toulouse-air-dev-secret`. Generate one with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

If you ran an older build, NiceGUI may have written visitor keys in clear text under `.nicegui/`. Those files are gitignored. Delete the `.nicegui/` folder, and set a new `STORAGE_SECRET`, before you keep using the app. The current build removes a stored `fal_key` from session storage the next time that browser opens the dashboard or Settings.

## Code execution

`answer_question` uses LangChain's pandas dataframe agent with tool calling. The model writes Python and the process runs it against the filtered frame. A person who can send a question can, through the model, run code as the user who started the server.

That is acceptable on `127.0.0.1` for someone exploring their own copy. It is not acceptable on a public host, a shared server, or a network where other people can open the page. Do not change the host to `0.0.0.0`. Do not put the app behind a reverse proxy on the public internet.

The local scripts `talking_llm.py` and `df_agent.py` have the same property: they run model-written Python.

## Network

- The dashboard listens on `127.0.0.1` and the port in `PORT` (8080 by default).
- A visitor key crosses the network once, when they press Save. Use the app on localhost. If you ever terminate TLS in front of it, do that yourself and still keep the process off the public internet, because of the code execution above.
- Docker Compose binds MongoDB to `127.0.0.1:27017` with no username or password. Do not change that binding to a public interface, and do not point `MONGODB_URI` at a database that contains anything besides this project.

## What this document does not claim

There is no sandbox around the agent, no rate limit, and no account system. Chat text is stored in MongoDB. Keys are not.
