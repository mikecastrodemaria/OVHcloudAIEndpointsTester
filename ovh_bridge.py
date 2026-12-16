"""Use OVHcloud AI Endpoints models in the apps that Ollama can launch.

    Claude Code, Codex... -> Ollama -> this bridge -> OVH

One command, nothing to configure (launch.bat / launch.sh call this):

    python ovh_bridge.py launch                  # pick an app and a model
    python ovh_bridge.py launch claude --model ovh/gpt-oss-120b

It runs a private Ollama for the session, so your own one is left alone.

Or add the models to your own Ollama, started with
OLLAMA_REMOTES=ollama.com,127.0.0.1 :

    python ovh_bridge.py register     # add the ovh/* models
    python ovh_bridge.py serve        # keep running while you use them
    python ovh_bridge.py unregister   # remove them

Standard library only. The OVH key is read from OVH_AI_ENDPOINTS_ACCESS_TOKEN,
the project .env or ~/.ovh-ai-endpoints.env, like the rest of the toolkit.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OVH_URL = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"
KEY_NAME = "OVH_AI_ENDPOINTS_ACCESS_TOKEN"
PREFIX = "ovh/"
PROJECT_ENV = Path(__file__).resolve().parent / ".env"
ENV_FILES = (PROJECT_ENV, Path.home() / ".ovh-ai-endpoints.env")
MIN_CONTEXT = 64_000  # tokens; what Ollama recommends for coding agents
VISION_HINTS = ("-vl-", "omni", "gemma-4", "mistral-small-3.2")


def ovh_key() -> str | None:
    if os.environ.get(KEY_NAME):
        return os.environ[KEY_NAME]
    for path in ENV_FILES:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            value = value.strip().strip("\"'")
            # .env.example ships with "votre-token-ovh-ici"
            if name.strip() == KEY_NAME and value and not value.startswith(("votre-", "your-")):
                return value
    return None


def save_key(key: str) -> None:
    lines = PROJECT_ENV.read_text(encoding="utf-8").splitlines() if PROJECT_ENV.is_file() else []
    lines = [line for line in lines if line.partition("=")[0].strip() != KEY_NAME]
    PROJECT_ENV.write_text("\n".join([*lines, f"{KEY_NAME}={key}"]) + "\n", encoding="utf-8")
    PROJECT_ENV.chmod(0o600)


def http(method: str, url: str, body: dict | None = None, key: str | None = None):
    headers = {"Content-Type": "application/json", "User-Agent": "ovh-bridge"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(request, timeout=600)


# --- Ollama request -> OpenAI request ---------------------------------------


def image_url(b64: str) -> str:
    kinds = {"/9j/": "jpeg", "iVBOR": "png", "R0lG": "gif", "UklG": "webp"}
    kind = next((k for magic, k in kinds.items() if b64.startswith(magic)), "png")
    return f"data:image/{kind};base64,{b64}"


def to_openai_message(msg: dict) -> dict:
    out = {"role": msg["role"], "content": msg.get("content", "")}
    if msg.get("images"):
        out["content"] = [{"type": "text", "text": out["content"]}] + [
            {"type": "image_url", "image_url": {"url": image_url(i)}} for i in msg["images"]
        ]
    if msg.get("tool_calls"):
        # Ollama carries arguments as an object, OpenAI as a JSON string.
        out["tool_calls"] = [
            {
                "id": call.get("id") or f"call_{n}",
                "type": "function",
                "function": {
                    "name": call["function"]["name"],
                    "arguments": json.dumps(call["function"].get("arguments") or {}),
                },
            }
            for n, call in enumerate(msg["tool_calls"])
        ]
    if msg["role"] == "tool":
        out["tool_call_id"] = msg.get("tool_call_id") or "call_0"
    return out


def to_openai_request(req: dict) -> dict:
    messages = [to_openai_message(m) for m in req.get("messages", [])]
    # Claude Code sends system messages mid-conversation, but some chat
    # templates only accept one at the start.
    for msg in messages[1:]:
        if msg["role"] == "system":
            msg["role"] = "user"
    out = {
        "model": req["model"].removesuffix(":latest"),
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    options = req.get("options") or {}
    names = {"temperature": "temperature", "top_p": "top_p", "seed": "seed",
             "stop": "stop", "num_predict": "max_tokens"}
    for ollama_name, openai_name in names.items():
        if options.get(ollama_name) is not None:
            out[openai_name] = options[ollama_name]
    if out.get("max_tokens", 1) <= 0:  # Ollama uses -1 for "no limit"
        del out["max_tokens"]
    if req.get("tools"):
        out["tools"] = req["tools"]
    if req.get("think") in ("low", "medium", "high"):
        out["reasoning_effort"] = req["think"]
    fmt = req.get("format")
    if fmt == "json":
        out["response_format"] = {"type": "json_object"}
    elif isinstance(fmt, dict):
        out["response_format"] = {
            "type": "json_schema", "json_schema": {"name": "response", "schema": fmt}}
    return out


# --- OpenAI stream -> Ollama stream ------------------------------------------


def ollama_chunks(stream, model: str):
    """Yield Ollama chat chunks from an OpenAI SSE stream."""
    started = time.monotonic_ns()
    calls: dict[int, dict] = {}
    usage: dict = {}
    finish = None
    empty = True

    def chunk(message: dict, **extra) -> dict:
        return {"model": model, "created_at": datetime.now(timezone.utc).isoformat(),
                "message": {"role": "assistant", "content": "", **message},
                "done": False, **extra}

    for raw in stream:
        line = raw.decode("utf-8").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        event = json.loads(payload)
        if event.get("error"):
            raise RuntimeError(str(event["error"]))
        empty = False
        usage = event.get("usage") or usage
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            finish = choice.get("finish_reason") or finish
            thinking = delta.get("reasoning_content") or delta.get("reasoning")
            if thinking:
                yield chunk({"thinking": thinking})
            if delta.get("content"):
                yield chunk({"content": delta["content"]})
            # Arguments arrive in fragments, but Ollama wants a full object.
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part.get("index", 0), {"id": "", "name": "", "args": ""})
                function = part.get("function") or {}
                call["id"] = part.get("id") or call["id"]
                call["name"] = function.get("name") or call["name"]
                call["args"] += function.get("arguments") or ""

    if empty:
        # What OVH sends, with a 200 status, when the prompt exceeds the context.
        raise RuntimeError("OVH returned an empty answer: the request is probably too long "
                           "for this model. Use fewer tools or a model with more context.")
    if finish is None:
        raise RuntimeError("OVH closed the stream before the answer was complete")
    if calls:
        yield chunk({"tool_calls": [
            {"id": c["id"], "function": {
                "index": i, "name": c["name"], "arguments": json.loads(c["args"] or "{}")}}
            for i, c in sorted(calls.items())
        ]})
    yield chunk({}, **{
        "done": True,
        "done_reason": "length" if finish == "length" else "stop",
        "total_duration": time.monotonic_ns() - started,
        "prompt_eval_count": usage.get("prompt_tokens", 0),
        "eval_count": usage.get("completion_tokens", 0),
    })


def merge(chunks) -> dict:
    """Collapse a stream into the single object expected when stream=false."""
    content, thinking, calls, last = "", "", [], {}
    for last in chunks:
        content += last["message"]["content"]
        thinking += last["message"].get("thinking", "")
        calls += last["message"].get("tool_calls", [])
    last["message"] = {"role": "assistant", "content": content}
    if thinking:
        last["message"]["thinking"] = thinking
    if calls:
        last["message"]["tool_calls"] = calls
    return last


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        if self.server.verbose:
            super().log_message(*args)

    def send_json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        # Browsers send Origin: stop web pages from spending the OVH key.
        if self.headers.get("Origin"):
            return self.send_json(403, {"error": "browser requests are not allowed"})
        if self.path != "/api/chat":
            return self.send_json(404, {"error": f"{self.path} is not supported"})

        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        try:
            upstream = http("POST", f"{OVH_URL}/chat/completions", to_openai_request(req), ovh_key())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            # Ollama answers a 401 with "sign in to ollama.com", so hide that code.
            status = 502 if exc.code == 401 else exc.code
            return self.send_json(status, {"error": f"OVH {exc.code}: {detail}"})
        except OSError as exc:
            return self.send_json(502, {"error": f"OVH unreachable: {exc}"})

        with upstream:
            chunks = ollama_chunks(upstream, req["model"])
            if req.get("stream") is False:
                try:
                    return self.send_json(200, merge(chunks))
                except (RuntimeError, ValueError, OSError) as exc:
                    return self.send_json(502, {"error": str(exc)})
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            try:
                for item in chunks:
                    self.wfile.write(json.dumps(item).encode() + b"\n")
                    self.wfile.flush()
            except ConnectionError:
                pass  # the client cancelled
            except (RuntimeError, ValueError, OSError) as exc:
                self.wfile.write(json.dumps({"error": str(exc)}).encode() + b"\n")


# --- Registering models in Ollama --------------------------------------------


def keep_model(model: dict) -> bool:
    """Keep models with enough context for a coding agent.

    This also drops OVH's moderation, translation and summary models,
    which all have 32k of context or less.
    """
    return model["context_length"] >= MIN_CONTEXT


def register(ollama: str, bridge: str, verbose: bool = True) -> None:
    with http("GET", f"{OVH_URL}/models", key=ovh_key()) as response:
        models = json.load(response)["data"]
    for model in models:
        # Speech, image and embedding models have no completion limit.
        if not model.get("max_completion_tokens") or not keep_model(model):
            continue
        capabilities = ["completion", "tools"]
        if any(hint in model["id"].lower() for hint in VISION_HINTS):
            capabilities.append("vision")
        body = {
            "model": PREFIX + model["id"], "from": model["id"], "remote_host": bridge,
            "stream": False,
            "info": {"model_family": "ovhcloud", "context_length": model["context_length"],
                     "capabilities": capabilities},
        }
        try:
            http("POST", f"{ollama}/api/create", body).close()
            if verbose:
                print("added  ", body["model"])
        except urllib.error.HTTPError as exc:
            print("FAILED ", body["model"], exc.read().decode("utf-8", "replace"))


def unregister(ollama: str) -> None:
    with http("GET", f"{ollama}/api/tags") as response:
        names = [m["name"] for m in json.load(response)["models"]]
    for name in names:
        if name.startswith(PREFIX):
            http("DELETE", f"{ollama}/api/delete", {"model": name}).close()
            print("removed", name)


# --- One-command launcher ----------------------------------------------------


def start_bridge(port: int, verbose: bool) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Bridge)
    server.verbose = verbose
    return server


def require_key() -> None:
    """Make sure a working OVH key is available, asking for it the first time."""
    key = ovh_key()
    typed = key is None
    if typed:
        if not sys.stdin.isatty():
            sys.exit(f"{KEY_NAME} is not set.")
        print("OVH key needed (OVHcloud Control Panel > Public Cloud > AI Endpoints > API keys).")
        key = getpass.getpass("Paste your OVH key (hidden): ").strip()
        if not key:
            sys.exit("No key given.")
    try:
        http("GET", f"{OVH_URL}/models", key=key).close()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            sys.exit("OVH rejected this key. Create a new one, then update it in your environment or .env.")
        raise
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            sys.exit("This Python has no HTTPS certificates, so the key was not checked or saved.\n"
                     "See Troubleshooting in README.md.")
        sys.exit(f"Cannot reach OVH: {exc.reason}")
    if typed:
        save_key(key)
        print(f"Key saved in {PROJECT_ENV}")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_ollama(ollama: str, url: str, models_dir: str) -> subprocess.Popen:
    env = {**os.environ, "OLLAMA_HOST": url, "OLLAMA_MODELS": models_dir,
           "OLLAMA_REMOTES": "ollama.com,127.0.0.1"}
    # Keep Ctrl+C in the app from also stopping this server.
    detach = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
              if os.name == "nt" else {"start_new_session": True})
    process = subprocess.Popen([ollama, "serve"], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach)
    for _ in range(150):
        if process.poll() is not None:
            break
        try:
            http("GET", f"{url}/api/version").close()
            return process
        except OSError:
            time.sleep(0.2)
    process.kill()
    sys.exit("Ollama did not start. Try `ollama serve` to see why.")


def app_args(args: list[str]) -> list[str]:
    """Turn off Codex's ChatGPT connectors, unless the user mentions them.

    They can add hundreds of tools to each request, more than most OVH models
    can hold. `--enable apps` after `--` keeps them.
    """
    if args[:1] != ["codex"] or "apps" in args or {"--restore", "--config", "--help", "-h"} & set(args):
        return args
    split = args.index("--") if "--" in args else len(args)
    return [*args[:split], "--", "--disable", "apps", *args[split + 1:]]


def launch(args: list[str]) -> int:
    """Run `ollama launch ARGS` against a private Ollama holding the OVH models."""
    ollama = shutil.which("ollama")
    if not ollama:
        sys.exit("Ollama is not installed: https://ollama.com/download")
    require_key()

    def stop(*_) -> None:
        sys.exit(1)

    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, stop)

    print("Preparing the OVH models...", flush=True)
    server = start_bridge(0, verbose=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{free_port()}"
    models_dir = tempfile.mkdtemp(prefix="ovh-bridge-")
    process = None
    try:
        process = start_ollama(ollama, url, models_dir)
        register(url, f"http://127.0.0.1:{server.server_port}", verbose=False)
        # From here Ctrl+C belongs to the app, not to this launcher.
        signal.signal(signal.SIGINT, lambda *_: None)
        return subprocess.call([ollama, "launch", *app_args(args)], env={**os.environ, "OLLAMA_HOST": url})
    finally:
        if process:
            process.terminate()
            process.wait()
        shutil.rmtree(models_dir, ignore_errors=True)


def main() -> None:
    # Everything after "launch" belongs to `ollama launch`.
    if sys.argv[1:2] == ["launch"]:
        sys.exit(launch(sys.argv[2:]))

    parser = argparse.ArgumentParser(description="OVHcloud AI Endpoints for Ollama")
    parser.add_argument("command", choices=["launch", "serve", "register", "unregister"])
    parser.add_argument("--port", type=int, default=11435, help="bridge port")
    parser.add_argument("--ollama", default="http://127.0.0.1:11434")
    args = parser.parse_args()

    if args.command == "register":
        register(args.ollama, f"http://127.0.0.1:{args.port}")
    elif args.command == "unregister":
        unregister(args.ollama)
    else:
        require_key()
        print(f"OVH bridge listening on http://127.0.0.1:{args.port}")
        start_bridge(args.port, verbose=True).serve_forever()


if __name__ == "__main__":
    main()
