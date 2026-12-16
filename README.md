# OVH AI Endpoints Toolkit

A lightweight Python toolkit for **[OVHcloud AI Endpoints](https://www.ovhcloud.com/en/public-cloud/ai-endpoints/)**. A single
OpenAI-compatible client (`ovh_client.py`) covers text, vision and image, and is
reused by three front-ends:

- a **command-line interface** (`cli.py`)
- a **Streamlit web app** (`app.py`)
- an **Ollama-compatible local server** (`ollama_server.py`)

It also ships local cost tracking, CSV batch processing, model pricing and
use-case filters, and a second access route through the HuggingFace router.

---

## Table of contents

- [Screenshots](#screenshots)
- [Features](#features)
- [Access routes](#access-routes)
- [Installation](#installation)
- [Authentication (tokens)](#authentication-tokens)
- [Command-line interface](#command-line-interface)
- [Web app](#web-app)
- [Launch coding apps on OVH models](#launch-coding-apps-on-ovh-models)
- [Ollama-compatible server](#ollama-compatible-server)
- [Usage tracking and cost](#usage-tracking-and-cost)
- [Batch processing](#batch-processing)
- [Configuration](#configuration)
- [Project layout](#project-layout)
- [Notes and limitations](#notes-and-limitations)
- [References](#references)
- [License](#license)

---

## Screenshots

### Image generation (SDXL)
![Image generation tab](assets/img_3.png)

### Batch processing (CSV)
![Batch CSV tab](assets/img_2.png)

### Usage and cost dashboard
![Usage tab](assets/img_1.png)

---

## Features

- One unified client for **text** (chat), **vision** (VLM) and **image** (SDXL).
- Two access routes: **OVH direct** and **HuggingFace router** (same code).
- **Streaming** chat output (token by token) in both the CLI and the web app.
- **Model catalog** helpers: pricing tags, free/paid filter, use-case categories
  (LLM, Reasoning, Visual, Code), mirroring the OVH catalog UX.
- **Image generation** with aspect-ratio presets, plus a dedicated SDXL endpoint
  for `negative_prompt`.
- **Local usage and cost tracking** in SQLite, with a dashboard tab.
- **CSV batch** processing from the CLI and the web app.
- **Ollama API compatibility** so existing tools pointed at `localhost:11434`
  work unchanged.
- **One-command launcher** for Claude Code, Codex, OpenCode and the other apps
  supported by `ollama launch`, running on OVH models.
- **Token storage** in a local `.env` (git-ignored), set from the CLI or the app.

---

## Access routes

| Route | Base URL | Token | Capabilities |
|-------|----------|-------|--------------|
| `ovh` | `https://oai.endpoints.kepler.ai.cloud.ovh.net/v1` | `OVH_AI_ENDPOINTS_ACCESS_TOKEN` | text, vision, **image** |
| `hf`  | `https://router.huggingface.co/v1` | `HF_TOKEN` | text, vision |

The `hf` route goes through HuggingFace, which uses OVHcloud as the inference
provider. You authenticate with a HuggingFace token, billing goes through your
HuggingFace account, and models are suffixed `:ovhcloud` (added automatically).
**Image generation is only available on the `ovh` route.** For most cases the
direct `ovh` route is the one to use.

---

## Installation

Requires Python 3.9+.

```bash
pip install -r requirements.txt
```

Or use the helper scripts, which create a virtual environment and a `.env`:

```bash
./install.sh      # macOS / Linux
install.bat       # Windows
```

Dependencies: `requests`, `pillow`, `streamlit`, `fastapi`, `uvicorn`, `pandas`.

---

## Authentication (tokens)

Tokens are read in this order: explicit argument, environment variable, then a
hidden file (`.env` in the project, or `~/.ovh-ai-endpoints.env`). Placeholder
values are ignored.

Three ways to provide a token:

```bash
# 1. Environment variable
export OVH_AI_ENDPOINTS_ACCESS_TOKEN="your-token"

# 2. CLI (saves to .env, chmod 600)
python cli.py login                 # prompts for the OVH token
python cli.py login --provider hf   # prompts for the HuggingFace token

# 3. Web app: sidebar > API tokens > Save
```

### Creating an OVHcloud token

Follow the official guide:
[AI Endpoints - Getting started](https://help.ovhcloud.com/csm/en-public-cloud-ai-endpoints-getting-started?id=kb_article_view&sysparm_article=KB0065401).
Steps:

1. Log in to the [OVHcloud Control Panel](https://www.ovh.com/manager/) and open
   the **Public Cloud** section.
2. Select an existing Public Cloud project, or create one (new projects get
   US$200 of free credit).
3. In the left menu, under **AI & Machine Learning**, open **AI Endpoints**.
4. Go to the **API keys** tab and click **Create a new API key**.
5. Give it a name (optionally scope it to specific models), confirm, and **copy
   the key** - it is shown only once.
6. Save it with `python cli.py login`, or paste it in the app sidebar, or export
   `OVH_AI_ENDPOINTS_ACCESS_TOKEN`.

A key allows 400 requests per minute. Without one, OVH now blocks you after very
few requests.

### Creating a HuggingFace token

Follow the
[Inference Providers / OVHcloud guide](https://huggingface.co/docs/inference-providers/en/providers/ovhcloud).
Steps:

1. Log in to [huggingface.co](https://huggingface.co/) and open
   [Settings > Access Tokens](https://huggingface.co/settings/tokens).
2. Click **Create new token**.
3. A **Read** token is enough for inference. If you use a fine-grained token,
   enable the **Make calls to Inference Providers** permission.
4. Name it, create it, and **copy the token** - shown only once.
5. Save it with `python cli.py login --provider hf`, or paste it in the app
   sidebar, or export `HF_TOKEN`.

Billing for the `hf` route goes through your HuggingFace account; check your
[Inference Providers settings](https://huggingface.co/settings/inference-providers)
to confirm OVHcloud is available and that billing is configured.

The `.env` file is git-ignored and never committed.

---

## Command-line interface

General form:

```bash
python cli.py [--provider ovh|hf] <command> [options]
```

`--provider` selects the access route (default `ovh`). Shortcut wrapper:
`./ovh.sh <command>` (macOS/Linux) or `ovh.bat <command>` (Windows).

### Commands

| Command  | Purpose |
|----------|---------|
| `login`  | Save a token to the local `.env` |
| `models` | List available models with pricing |
| `chat`   | Generate text, or query an image (vision) |
| `image`  | Generate an image (SDXL) |
| `batch`  | Run a CSV of prompts through a chat model |

### `login`

```bash
python cli.py login                       # prompts (hidden input) for OVH token
python cli.py login --provider hf         # HuggingFace token
python cli.py login --token "xxxxx"       # non-interactive (avoid in shared shells)
```

### `models`

```bash
python cli.py models                      # all models with price tags
python cli.py models --filter free        # only free models
python cli.py models --filter paid        # only paid models
python cli.py --provider hf models        # models on the HuggingFace route
```

### `chat`

```bash
python cli.py chat "Explain photosynthesis in one sentence."
python cli.py chat "Summarize this." --model gpt-oss-20b --system "You are concise."
python cli.py chat "Tell a long story." --no-stream      # disable live streaming
python cli.py chat "Capital of France?" --provider hf --model openai/gpt-oss-120b
```

Vision (a multimodal model plus an image URL):

```bash
python cli.py chat "Describe this image." --provider hf \
    --model Qwen/Qwen2.5-VL-72B-Instruct --image-url https://example.com/photo.jpg
```

Options: `--model`, `--system`, `--image-url`, `--temperature`, `--max-tokens`,
`--no-stream`.

### `image`

```bash
python cli.py image "an astronaut cat on the moon, 4k" -o cat.png
python cli.py image "a logo, flat design" --size 1024x1536
python cli.py image "a serene lake" --raw --negative-prompt "people, text, watermark"
```

Options: `-o/--output`, `--model`, `--size`, `--seed`, `--negative-prompt`,
`--raw`. Allowed sizes: `256x256`, `512x512`, `1024x1024`, `1024x1536`,
`1536x1024`, `1792x1024`, `1024x1792`, `auto`. `--negative-prompt` requires
`--raw` (dedicated SDXL endpoint).

### `batch`

```bash
python cli.py batch prompts.csv -o results.csv --column prompt --model Mistral-7B-Instruct-v0.3
```

Reads the CSV, runs each row in the chosen column through the model, and writes
the same rows back with an added `response` column. Options: `-o/--output`,
`--column`, `--model`, `--system`, `--temperature`, `--max-tokens`.

---

## Web app

```bash
streamlit run app.py
# or: ./start.sh  (macOS/Linux)  /  start.bat  (Windows)
```

The app opens in the browser. Layout:

- **Sidebar**: choose the access route, manage both tokens (with a Save button
  that writes to `.env`), and refresh the live model list.
- **Image tab**: pick the model (with price tag and free/paid filter), an aspect
  ratio, and a prompt. Optionally tick "Use dedicated SDXL endpoint" to enable a
  negative prompt. A progress bar shows elapsed time; the result can be
  downloaded.
- **Chat / Vision tab**: a "Select your use case" selector (LLM, Reasoning,
  Visual, Code) filters the model list, mirroring the OVH catalog. Answers
  stream in live. Provide an image URL to query a vision model.
- **Batch (CSV) tab**: upload a CSV, choose the prompt column and model, run, and
  download the results.
- **Usage tab**: total calls, tokens and estimated cost, a breakdown by model,
  and a cost-per-day chart.

---

## Launch coding apps on OVH models

`ollama launch` starts coding apps (Claude Code, Codex, OpenCode...) on Ollama
models. `launch.bat` / `launch.sh` do the same with OVH models.

You need [Ollama](https://ollama.com/download), Python 3.9+ and an OVH key. There
is nothing to install: this part only uses the Python standard library.

```bash
launch.bat                                    # Windows: pick an app and a model
./launch.sh                                   # macOS / Linux
launch.bat claude                             # pick a model for Claude Code
launch.bat claude --model ovh/gpt-oss-120b    # start directly
launch.bat codex --model ovh/gpt-oss-120b -- --sandbox workspace-write
```

The app opens in the current folder, so run the script from your project. The
first run asks for your OVH key and saves it in `.env`.

How it works:

```text
app -> private Ollama -> ovh_bridge.py -> OVH AI Endpoints
```

The private Ollama only lives for the session. Your own Ollama and its models are
not changed. Only chat models with at least 64k tokens of context are listed (see
`MIN_CONTEXT` in `ovh_bridge.py`).

For Codex, the script turns off the ChatGPT connectors (`--disable apps`): they can
add hundreds of tools, more than most models can hold. This applies when you name
the app (`launch.bat codex`), not when you pick it in the menu. To keep them, use a
model with a large context and add `-- --enable apps`.

Some apps save the Ollama address in their own settings, and it changes at each
launch. Start them with the script every time, or undo it with
`ollama launch <app> --restore`.

### Shortcuts: `claude-local` and `codex-local`

```bash
shortcuts.bat                                 # Windows
./shortcuts.sh                                # macOS / Linux
```

This adds two commands that start Claude Code and Codex on `ovh/gpt-oss-120b`. Open
a new terminal, go to your project and run `claude-local`. Arguments go to the app:
`claude-local -p "summarize the README"`.

It also adds two icons, in the Start menu on Windows and in Applications on macOS.
They ask for the project folder first. On macOS, allow the app to control Terminal
the first time.

| | Windows | macOS / Linux |
|---|---|---|
| Change the model | `shortcuts.bat -Model ovh/NAME` | `./shortcuts.sh --model ovh/NAME` |
| Remove everything | `shortcuts.bat -Uninstall` | `./shortcuts.sh --uninstall` |

The names say "local", but the models run at OVH: your code is sent there and usage
is billed. If you move this folder, run the script again.

### Troubleshooting

- **"This Python has no HTTPS certificates"**: on macOS with Python from python.org,
  run `Install Certificates.command` from the Python folder in Applications. On
  Windows, MSYS2 Python can cause this: install Python from python.org.
- **"failed to get codex version"**, or Codex does not start: reinstall it with
  `npm uninstall -g @openai/codex`, then
  `npm install -g @openai/codex@latest --include=optional`.
- **"OVH returned an empty answer"**: the request is too long for the model. Use
  fewer tools or a model with more context.
- **Codex says hooks need review**: they come from your own Codex setup, not from
  this project. They stay off until you approve them.

### Use your own Ollama instead

To see the `ovh/*` models next to your local ones, start Ollama with
`OLLAMA_REMOTES=ollama.com,127.0.0.1` in its environment, then:

```bash
python ovh_bridge.py register      # add the models (once)
python ovh_bridge.py serve         # keep running while you use them
python ovh_bridge.py unregister    # remove the models
```

---

## Ollama-compatible server

Run a local server that speaks the Ollama API on port 11434, backed by OVH. Any
tool already configured for `http://localhost:11434` works unchanged.

```bash
python ollama_server.py                 # ovh route, port 11434
python ollama_server.py --provider hf   # HuggingFace route
python ollama_server.py --port 11500    # custom port
# or: ./serve.sh  /  serve.bat
```

Endpoints: `GET /`, `GET /api/version`, `GET /api/tags`, `POST /api/chat`,
`POST /api/generate`. This is a text/chat proxy; image generation stays in the
CLI and the web app. It does not support tool calls: for coding apps, use
[the launcher](#launch-coding-apps-on-ovh-models).

Quick test:

```bash
curl http://localhost:11434/api/chat -d '{
  "model": "Mistral-7B-Instruct-v0.3",
  "messages": [{"role": "user", "content": "Hello!"}]
}'
```

---

## Usage tracking and cost

Every chat and image call is logged to a local SQLite database (`usage.db`,
git-ignored): timestamp, provider, model, token counts and estimated cost. The
web app's **Usage** tab shows totals, a per-model breakdown and a cost-per-day
chart. Cost is estimated from catalog pricing; free models and images count as 0.

For a shared internal server, point the database at a common volume so the whole
team's usage is consolidated:

```bash
export OVH_USAGE_DB=/srv/ovh-toolkit/usage.db
```

---

## Batch processing

Both the CLI `batch` command and the web app's Batch tab take a CSV, run a chosen
column of prompts through a model, and return the rows with an added `response`
column. Useful for bulk classification, translation, reformulation or
summarization. Errors on a row are written as `ERROR: ...` in that row rather
than stopping the whole job.

---

## Configuration

| Variable | Purpose |
|----------|---------|
| `OVH_AI_ENDPOINTS_ACCESS_TOKEN` | Token for the `ovh` route |
| `HF_TOKEN` | Token for the `hf` route |
| `OVH_USAGE_DB` | Path to the usage SQLite file (default: project `usage.db`) |

---

## Project layout

| File | Role |
|------|------|
| `ovh_client.py` | Unified client: `chat`, `chat_stream`, `generate_image`, `list_models`, pricing/category helpers, token loading |
| `cli.py` | Command-line interface |
| `app.py` | Streamlit web app (Image, Chat/Vision, Batch, Usage) |
| `ollama_server.py` | Ollama-compatible local server (proxy to OVH) |
| `ovh_bridge.py` | Runs coding apps on OVH models through Ollama |
| `usage.py` | Local SQLite usage and cost tracking |
| `requirements.txt` | Python dependencies |
| `shortcuts` | Adds the `claude-local` and `codex-local` commands and icons (`.sh`, `.bat`, `.ps1`) |
| `install/start/serve/launch/ovh/setup_git` | Helper scripts in `.sh` and `.bat` |

---

## Notes and limitations

- **Rate limits** (ovh route): 400 requests/min with a token. Anonymous access is
  nearly closed (a limit of 1 request was returned in December 2026).
- **Image seed**: tested on both routes; it is sent but **not honored** by OVH
  SDXL (the same seed yields different images). Treat it as best-effort only.
- **negative_prompt**: only via the dedicated SDXL endpoint (`--raw`, or the
  "Use dedicated SDXL endpoint" checkbox). The default OpenAI route rejects it.
- **Prompt moderation**: OVH automatically screens image prompts with a guard
  model. This is free but appears in your OVH usage dashboard.
- **Free models** to start with (ovh route): `stable-diffusion-xl-base-v10`
  (image), `nvr-tts-*` (text-to-speech), `Qwen3Guard-Gen-*` (moderation).
- **Free credit**: new Public Cloud projects get US$200 of credit, enough to
  test the paid models extensively.

---

## References

- **[OVHcloud AI Endpoints](https://www.ovhcloud.com/en/public-cloud/ai-endpoints/)**
  is OVHcloud's serverless inference platform. It exposes a curated catalog of
  pre-trained models (LLMs, vision, image, speech) behind a simple,
  OpenAI-compatible API, hosted on OVHcloud's European infrastructure with a
  focus on data privacy and GDPR compliance. This is the `ovh` route used by
  default in this toolkit, authenticated with `OVH_AI_ENDPOINTS_ACCESS_TOKEN`.

- **[OVHcloud as a HuggingFace Inference Provider](https://huggingface.co/docs/inference-providers/en/providers/ovhcloud)**
  documents the alternative `hf` route. Here you call the HuggingFace router
  (`https://router.huggingface.co/v1`) with a HuggingFace token, and HuggingFace
  dispatches the request to OVHcloud as the backend compute provider (selected by
  the `:ovhcloud` model suffix). Authentication and billing go through your
  HuggingFace account rather than OVHcloud. This route covers chat (LLM) and
  vision (VLM); image generation stays on the direct `ovh` route.

---

## License

This project is licensed under the **PolyForm Noncommercial License 1.0.0**:
use is permitted for noncommercial purposes only. See [LICENSE.md](LICENSE.md)
for the full text. For commercial use, contact the author for a separate license.
