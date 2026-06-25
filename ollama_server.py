"""Ollama-compatible local server backed by OVHcloud AI Endpoints.

Starts a local HTTP server that speaks the Ollama API on the default
Ollama port (11434). Any tool already configured for Ollama
(http://localhost:11434) transparently talks to OVH AI Endpoints instead.

Implemented endpoints:
    GET  /                 -> "Ollama is running"
    GET  /api/tags         -> list available models
    POST /api/chat         -> chat (streaming, Ollama format)
    POST /api/generate     -> single-prompt generate (streaming)
    GET  /api/version      -> version stub

Run:
    python ollama_server.py                 # provider ovh, port 11434
    python ollama_server.py --provider hf --port 11434

Note: this is a text/chat proxy. Image generation is not part of the
Ollama chat API and is available through cli.py / app.py instead.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

from ovh_client import OVHEndpointsClient, OVHEndpointsError

app = FastAPI(title="OVH AI Endpoints (Ollama-compatible)")

# Filled in by main() before the server starts.
PROVIDER = "ovh"
_client: OVHEndpointsClient | None = None


def get_client() -> OVHEndpointsClient:
    global _client
    if _client is None:
        _client = OVHEndpointsClient(provider=PROVIDER)
    return _client


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_model(name: str) -> str:
    """Drop the ':latest' tag that Ollama clients often append."""
    if name.endswith(":latest"):
        return name[: -len(":latest")]
    return name


@app.get("/")
async def root() -> PlainTextResponse:
    return PlainTextResponse("Ollama is running")


@app.get("/api/version")
async def version() -> JSONResponse:
    return JSONResponse({"version": "ovh-endpoints-proxy"})


@app.get("/api/tags")
async def tags() -> JSONResponse:
    try:
        ids = get_client().list_models()
    except OVHEndpointsError as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)
    models = [
        {
            "name": f"{mid}:latest",
            "model": f"{mid}:latest",
            "modified_at": _now(),
            "size": 0,
            "digest": "",
            "details": {"family": "ovhcloud", "format": "api"},
        }
        for mid in ids
    ]
    return JSONResponse({"models": models})


def _messages_to_prompt(messages: list[dict]) -> tuple[str, str | None, str | None]:
    """Reduce an Ollama messages array to (prompt, system, image_url)."""
    system = None
    image_url = None
    prompt_parts: list[str] = []
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content", "")
        if role == "system":
            system = content
        else:
            prompt_parts.append(content)
        for img in msg.get("images", []) or []:
            image_url = img
    return "\n".join(prompt_parts), system, image_url


@app.post("/api/chat")
async def api_chat(request: Request) -> StreamingResponse:
    body = await request.json()
    model = _clean_model(body.get("model", "Mistral-7B-Instruct-v0.3"))
    stream = body.get("stream", True)
    prompt, system, image_url = _messages_to_prompt(body.get("messages", []))
    options = body.get("options", {}) or {}
    temperature = options.get("temperature", 0.7)

    def gen():
        client = get_client()
        try:
            for chunk in client.chat_stream(
                prompt, model=model, system=system,
                temperature=temperature, image_url=image_url,
            ):
                yield json.dumps({
                    "model": model,
                    "created_at": _now(),
                    "message": {"role": "assistant", "content": chunk},
                    "done": False,
                }) + "\n"
            yield json.dumps({
                "model": model,
                "created_at": _now(),
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "stop",
            }) + "\n"
        except OVHEndpointsError as exc:
            yield json.dumps({"error": str(exc), "done": True}) + "\n"

    if not stream:
        # Collapse the stream into a single Ollama-style response.
        content = "".join(
            json.loads(line)["message"]["content"]
            for line in gen() if '"message"' in line
        )
        return JSONResponse({
            "model": model, "created_at": _now(),
            "message": {"role": "assistant", "content": content},
            "done": True, "done_reason": "stop",
        })
    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.post("/api/generate")
async def api_generate(request: Request) -> StreamingResponse:
    body = await request.json()
    model = _clean_model(body.get("model", "Mistral-7B-Instruct-v0.3"))
    stream = body.get("stream", True)
    prompt = body.get("prompt", "")
    system = body.get("system")
    options = body.get("options", {}) or {}
    temperature = options.get("temperature", 0.7)

    def gen():
        client = get_client()
        try:
            for chunk in client.chat_stream(
                prompt, model=model, system=system, temperature=temperature
            ):
                yield json.dumps({
                    "model": model, "created_at": _now(),
                    "response": chunk, "done": False,
                }) + "\n"
            yield json.dumps({
                "model": model, "created_at": _now(),
                "response": "", "done": True, "done_reason": "stop",
            }) + "\n"
        except OVHEndpointsError as exc:
            yield json.dumps({"error": str(exc), "done": True}) + "\n"

    if not stream:
        text = "".join(
            json.loads(line)["response"]
            for line in gen() if '"response"' in line
        )
        return JSONResponse({
            "model": model, "created_at": _now(),
            "response": text, "done": True, "done_reason": "stop",
        })
    return StreamingResponse(gen(), media_type="application/x-ndjson")


def main() -> None:
    global PROVIDER
    parser = argparse.ArgumentParser(description="Ollama-compatible server backed by OVH AI Endpoints.")
    parser.add_argument("--provider", choices=["ovh", "hf"], default="ovh")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11434, help="Default: 11434 (Ollama port)")
    args = parser.parse_args()
    PROVIDER = args.provider
    # Fail fast if the token is missing.
    get_client()
    print(f"Serving OVH ({args.provider}) as Ollama on http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
