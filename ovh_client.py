"""Unified client for OVHcloud AI Endpoints.

A single client for every model, through an OpenAI-compatible endpoint.
Two possible routes ("providers"):

    - "ovh" : direct OVH endpoint (text, vision AND image).
              Token: OVH_AI_ENDPOINTS_ACCESS_TOKEN.
    - "hf"  : HuggingFace router, OVHcloud as inference provider
              (text and vision only, no image).
              Token: HF_TOKEN. Models are suffixed ":ovhcloud".

Switching model = changing a string. Switching route = changing "provider".

Tokens: read from the environment first, otherwise auto-loaded from a hidden
file (.env in the project, or ~/.ovh-ai-endpoints.env). Use save_token() or
`python cli.py login` to store one.
"""

from __future__ import annotations

import base64
import io
import json
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

import requests

try:
    from PIL import Image
except ImportError:  # pillow is optional until we manipulate the image
    Image = None


# Sizes accepted by the OVH /v1/images/generations endpoint.
ALLOWED_IMAGE_SIZES = [
    "256x256", "512x512", "1024x1024",
    "1024x1536", "1536x1024", "1792x1024", "1024x1792", "auto",
]

# Dedicated SDXL endpoint. Unlike the OpenAI route it honors `seed` and
# accepts a `negative_prompt`, and returns raw image bytes (not base64).
SDXL_RAW_URL = "https://stable-diffusion-xl.endpoints.kepler.ai.cloud.ovh.net/api/text2image"

# Hidden files scanned for tokens (first match wins, env always takes priority).
_PROJECT_DIR = Path(__file__).resolve().parent
ENV_FILES = [
    Path.cwd() / ".env",
    _PROJECT_DIR / ".env",
    Path.home() / ".ovh-ai-endpoints.env",
]


def _parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        if not path.is_file():
            return data
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return data


_PLACEHOLDER_HINTS = ("your-", "votre-", "-here", "-ici")


def _looks_like_placeholder(value: str) -> bool:
    low = value.lower()
    return not value or any(hint in low for hint in _PLACEHOLDER_HINTS)


def autoload_env() -> None:
    """Load tokens from the hidden files into the environment if not set.

    Placeholder values (e.g. 'your-ovh-token-here') are ignored.
    """
    for path in ENV_FILES:
        for key, value in _parse_env_file(path).items():
            if _looks_like_placeholder(value):
                continue
            os.environ.setdefault(key, value)


def save_token(
    value: str,
    env_name: str = "OVH_AI_ENDPOINTS_ACCESS_TOKEN",
    path: Path | None = None,
) -> Path:
    """Persist a token into a hidden file (default: project .env), chmod 600."""
    target = path or (_PROJECT_DIR / ".env")
    data = _parse_env_file(target)
    data[env_name] = value
    target.write_text("\n".join(f"{k}={v}" for k, v in data.items()) + "\n",
                      encoding="utf-8")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass  # e.g. Windows
    os.environ[env_name] = value
    return target


# Configuration of the two access routes.
PROVIDERS: dict[str, dict[str, Any]] = {
    "ovh": {
        "base_url": "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
        "token_env": "OVH_AI_ENDPOINTS_ACCESS_TOKEN",
        "model_suffix": "",
        "supports_image": True,
    },
    "hf": {
        "base_url": "https://router.huggingface.co/v1",
        "token_env": "HF_TOKEN",
        "model_suffix": ":ovhcloud",
        "supports_image": False,
    },
}

# Pricing metadata (EUR), taken from the OVH AI Endpoints catalog.
# tier: "free" or "paid". For paid models, input/output are EUR per million
# tokens unless unit says otherwise. None means not applicable.
MODEL_PRICING: dict[str, dict[str, Any]] = {
    "stable-diffusion-xl-base-v10": {"tier": "free"},
    "nvr-tts-en-us": {"tier": "free"},
    "nvr-tts-de-de": {"tier": "free"},
    "nvr-tts-es-es": {"tier": "free"},
    "nvr-tts-it-it": {"tier": "free"},
    "Qwen3Guard-Gen-8B": {"tier": "free"},
    "Qwen3Guard-Gen-0.6B": {"tier": "free"},
    "gpt-oss-20b": {"tier": "paid", "input": 0.04, "output": 0.15, "unit": "Mtoken"},
    "gpt-oss-120b": {"tier": "paid", "input": 0.08, "output": 0.4, "unit": "Mtoken"},
    "Mistral-7B-Instruct-v0.3": {"tier": "paid", "input": 0.1, "output": 0.1, "unit": "Mtoken"},
    "Mistral-Nemo-Instruct-2407": {"tier": "paid", "input": 0.13, "output": 0.13, "unit": "Mtoken"},
    "Mistral-Small-3.2-24B-Instruct-2506": {"tier": "paid", "input": 0.09, "output": 0.28, "unit": "Mtoken"},
    "Meta-Llama-3_3-70B-Instruct": {"tier": "paid", "input": 0.67, "output": 0.67, "unit": "Mtoken"},
    "Qwen2.5-VL-72B-Instruct": {"tier": "paid", "input": 0.91, "output": 0.91, "unit": "Mtoken"},
    "Qwen3-Coder-30B-A3B-Instruct": {"tier": "paid", "input": 0.06, "output": 0.22, "unit": "Mtoken"},
    "bge-m3": {"tier": "paid", "input": 0.01, "output": None, "unit": "Mtoken"},
    "bge-multilingual-gemma2": {"tier": "paid", "input": 0.01, "output": None, "unit": "Mtoken"},
    "Qwen3-Embedding-8B": {"tier": "paid", "input": 0.1, "output": None, "unit": "Mtoken"},
    "whisper-large-v3": {"tier": "paid", "input": 0.00004083, "output": None, "unit": "second"},
    "whisper-large-v3-turbo": {"tier": "paid", "input": 0.00001278, "output": None, "unit": "second"},
    # HF-style ids (same models via the HF router)
    "openai/gpt-oss-20b": {"tier": "paid", "input": 0.04, "output": 0.15, "unit": "Mtoken"},
    "openai/gpt-oss-120b": {"tier": "paid", "input": 0.08, "output": 0.4, "unit": "Mtoken"},
    "Qwen/Qwen2.5-VL-72B-Instruct": {"tier": "paid", "input": 0.91, "output": 0.91, "unit": "Mtoken"},
}


def price_label(model: str) -> str:
    """Human-readable price tag for a model id (handles ':ovhcloud' suffix)."""
    key = model.split(":")[0]
    info = MODEL_PRICING.get(key) or MODEL_PRICING.get(model)
    if not info:
        return "price n/a"
    if info["tier"] == "free":
        return "Free"
    unit = info.get("unit", "Mtoken")
    if unit == "second":
        return f"{info['input']}EUR/s"
    if info.get("output") is None:
        return f"{info['input']}EUR/Mtok"
    return f"in {info['input']} / out {info['output']} EUR/Mtok"


def model_tier(model: str) -> str:
    """Return 'free', 'paid' or 'unknown' for a model id."""
    key = model.split(":")[0]
    info = MODEL_PRICING.get(key) or MODEL_PRICING.get(model)
    return info["tier"] if info else "unknown"


def model_option_label(model: str) -> str:
    """Label used in dropdowns, e.g. 'gpt-oss-120b  -  in 0.08 / out 0.4 EUR/Mtok'."""
    return f"{model}  -  {price_label(model)}"


# Use-case category per model (mirrors the OVH catalog categories).
MODEL_CATEGORY: dict[str, str] = {
    "Mistral-7B-Instruct-v0.3": "LLM",
    "Meta-Llama-3_3-70B-Instruct": "LLM",
    "Mistral-Nemo-Instruct-2407": "LLM",
    "gpt-oss-20b": "Reasoning LLM",
    "gpt-oss-120b": "Reasoning LLM",
    "Mistral-Small-3.2-24B-Instruct-2506": "Visual LLM",
    "Qwen2.5-VL-72B-Instruct": "Visual LLM",
    "Qwen3-Coder-30B-A3B-Instruct": "Code LLM",
    "bge-m3": "Embeddings",
    "bge-multilingual-gemma2": "Embeddings",
    "Qwen3-Embedding-8B": "Embeddings",
    "Qwen3Guard-Gen-8B": "LLM Guard",
    "Qwen3Guard-Gen-0.6B": "LLM Guard",
    "stable-diffusion-xl-base-v10": "Image Generation",
    "whisper-large-v3": "Speech To Text",
    "whisper-large-v3-turbo": "Speech To Text",
    "nvr-tts-en-us": "Text To Speech",
    "nvr-tts-de-de": "Text To Speech",
    "nvr-tts-es-es": "Text To Speech",
    "nvr-tts-it-it": "Text To Speech",
    # HF-style ids
    "openai/gpt-oss-20b": "Reasoning LLM",
    "openai/gpt-oss-120b": "Reasoning LLM",
    "Qwen/Qwen2.5-VL-72B-Instruct": "Visual LLM",
}

# Display order for the chat use-case selector.
CHAT_CATEGORIES = ["LLM", "Reasoning LLM", "Visual LLM", "Code LLM"]


def model_category(model: str) -> str:
    """Return the use-case category for a model id, or 'Other'."""
    key = model.split(":")[0]
    return MODEL_CATEGORY.get(key) or MODEL_CATEGORY.get(model, "Other")


def models_in_category(models: list[str], category: str) -> list[str]:
    """Filter models by use-case category. 'All' returns everything."""
    if category == "All":
        return models
    return [m for m in models if model_category(m) == category]


def filter_models(models: list[str], tier: str) -> list[str]:
    """Filter a list of model ids by tier: 'all', 'free' or 'paid'."""
    if tier == "all":
        return models
    return [m for m in models if model_tier(m) == tier]


def estimate_cost(model: str, input_tokens: int = 0, output_tokens: int = 0) -> float:
    """Estimate the EUR cost of a call from token counts (0 for free models)."""
    key = model.split(":")[0]
    info = MODEL_PRICING.get(key) or MODEL_PRICING.get(model)
    if not info or info.get("tier") == "free":
        return 0.0
    if info.get("unit") == "second":
        return 0.0  # billed per second, not per token; not tracked here
    cost = (input_tokens / 1_000_000) * (info.get("input") or 0.0)
    if info.get("output") is not None:
        cost += (output_tokens / 1_000_000) * info["output"]
    return cost


# Handy models to get started, per route. The real list comes from list_models().
KNOWN_MODELS: dict[str, dict[str, list[str]]] = {
    "ovh": {
        "image": ["stable-diffusion-xl-base-v10"],  # free
        "chat": [
            "Mistral-7B-Instruct-v0.3",
            "Meta-Llama-3_3-70B-Instruct",
            "gpt-oss-20b",
            "gpt-oss-120b",
        ],
    },
    "hf": {
        "image": [],  # not supported through the HF router for OVHcloud
        "chat": [
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "Qwen/Qwen2.5-VL-72B-Instruct",  # vision (VLM)
        ],
    },
}


class OVHEndpointsError(RuntimeError):
    """Error returned by the API (status != 2xx) or a configuration problem."""


@dataclass
class OVHEndpointsClient:
    """Minimal, reusable client for AI Endpoints.

    Direct OVH route example:
        client = OVHEndpointsClient(provider="ovh")
        png = client.generate_image("an astronaut cat, 4k")
        txt = client.chat("Explain photosynthesis in one sentence.")

    HuggingFace route example:
        client = OVHEndpointsClient(provider="hf")
        txt = client.chat("Capital of France?", model="openai/gpt-oss-120b")
        # Vision (VLM):
        txt = client.chat("Describe the image.", model="Qwen/Qwen2.5-VL-72B-Instruct",
                          image_url="https://example/photo.jpg")

    Streaming:
        for chunk in client.chat_stream("Tell me a story."):
            print(chunk, end="", flush=True)
    """

    provider: str = "ovh"
    token: str | None = None
    base_url: str | None = None
    timeout: int = 120
    on_usage: Callable[[dict], None] | None = None
    _session: requests.Session = field(default_factory=requests.Session, repr=False)

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise OVHEndpointsError(
                f"Unknown provider: {self.provider!r}. Choices: {list(PROVIDERS)}"
            )
        conf = PROVIDERS[self.provider]
        self.base_url = (self.base_url or conf["base_url"]).rstrip("/")
        self.token = self.token or os.getenv(conf["token_env"])
        if not self.token:
            raise OVHEndpointsError(
                f"No token. Set {conf['token_env']}, run `python cli.py login`, "
                "or pass token=... to the client."
            )

    # -- internals -------------------------------------------------------

    @property
    def _conf(self) -> dict[str, Any]:
        return PROVIDERS[self.provider]

    def _resolve_model(self, model: str) -> str:
        """Append the route suffix when needed (e.g. ':ovhcloud')."""
        suffix = self._conf["model_suffix"]
        if suffix and not model.endswith(suffix):
            return f"{model}{suffix}"
        return model

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        resp = self._session.post(
            url, headers=self._headers(), json=payload, timeout=self.timeout
        )
        if resp.status_code == 429:
            raise OVHEndpointsError(
                "429: rate limit reached (2/min anonymous, 400/min with a token)."
            )
        if not resp.ok:
            raise OVHEndpointsError(f"{resp.status_code}: {resp.text}")
        return resp.json()

    def _build_messages(
        self, prompt: str, system: str | None, image_url: str | None
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        if image_url:
            user_content: Any = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]
        else:
            user_content = prompt
        messages.append({"role": "user", "content": user_content})
        return messages

    def _emit_usage(self, model: str, kind: str, in_tok: int, out_tok: int) -> None:
        if self.on_usage:
            try:
                self.on_usage({
                    "provider": self.provider,
                    "model": model.split(":")[0],
                    "kind": kind,
                    "input_tokens": int(in_tok),
                    "output_tokens": int(out_tok),
                })
            except Exception:  # logging must never break a generation
                pass

    # -- public API ------------------------------------------------------

    def list_models(self) -> list[str]:
        """Return the list of available model identifiers."""
        url = f"{self.base_url}/models"
        resp = self._session.get(url, headers=self._headers(), timeout=self.timeout)
        if not resp.ok:
            raise OVHEndpointsError(f"{resp.status_code}: {resp.text}")
        data = resp.json().get("data", [])
        return sorted(m.get("id", "") for m in data if m.get("id"))

    def chat(
        self,
        prompt: str,
        model: str = "Mistral-7B-Instruct-v0.3",
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 512,
        image_url: str | None = None,
    ) -> str:
        """Text (text-to-text) or vision (VLM) call via /chat/completions.

        Pass image_url to query a multimodal (VLM) model.
        Returns the textual content of the response directly.
        """
        payload = {
            "model": self._resolve_model(model),
            "messages": self._build_messages(prompt, system, image_url),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        data = self._post("/chat/completions", payload)
        usage = data.get("usage", {}) or {}
        self._emit_usage(
            model, "chat",
            usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
        )
        return data["choices"][0]["message"]["content"]

    def chat_stream(
        self,
        prompt: str,
        model: str = "Mistral-7B-Instruct-v0.3",
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 512,
        image_url: str | None = None,
    ) -> Iterator[str]:
        """Same as chat() but yields text chunks as they arrive (streaming)."""
        payload = {
            "model": self._resolve_model(model),
            "messages": self._build_messages(prompt, system, image_url),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        url = f"{self.base_url}/chat/completions"
        prompt_tokens = 0
        completion_tokens = 0
        text_len = 0
        with self._session.post(
            url, headers=self._headers(), json=payload, stream=True, timeout=self.timeout
        ) as resp:
            if resp.status_code == 429:
                raise OVHEndpointsError(
                    "429: rate limit reached (2/min anonymous, 400/min with a token)."
                )
            if not resp.ok:
                raise OVHEndpointsError(f"{resp.status_code}: {resp.text}")
            for raw in resp.iter_lines():
                if not raw:
                    continue
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if obj.get("usage"):
                    prompt_tokens = obj["usage"].get("prompt_tokens", prompt_tokens)
                    completion_tokens = obj["usage"].get("completion_tokens", completion_tokens)
                choices = obj.get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {}).get("content")
                    if delta:
                        text_len += len(delta)
                        yield delta
        # Emit usage once the stream is fully consumed.
        if not completion_tokens and text_len:
            completion_tokens = max(1, text_len // 4)  # rough fallback estimate
        self._emit_usage(model, "chat", prompt_tokens, completion_tokens)

    def generate_image(
        self,
        prompt: str,
        model: str = "stable-diffusion-xl-base-v10",
        size: str = "1024x1024",
        seed: int | None = None,
        negative_prompt: str | None = None,
        raw: bool = False,
    ) -> bytes:
        """Generate an image (text-to-image). Returns raw image bytes.

        Two backends (ovh route only):
          - default (raw=False): OpenAI /images/generations. Supports `size`,
            ignores `seed`, and does NOT accept `negative_prompt`.
          - raw=True: the dedicated SDXL endpoint. Honors `seed` and accepts
            `negative_prompt` (SDXL only; `size` is not used).
        """
        if not self._conf["supports_image"]:
            raise OVHEndpointsError(
                f"The {self.provider!r} route does not offer image generation. "
                "Use provider='ovh'."
            )
        if raw:
            data = self._generate_image_raw(prompt, negative_prompt, seed)
            self._emit_usage(model, "image", 0, 0)
            return data
        if negative_prompt:
            raise OVHEndpointsError(
                "negative_prompt is only supported with raw=True (dedicated SDXL endpoint)."
            )
        if size not in ALLOWED_IMAGE_SIZES:
            raise OVHEndpointsError(
                f"Unsupported size {size!r}. Allowed: {', '.join(ALLOWED_IMAGE_SIZES)}"
            )
        payload: dict[str, Any] = {"model": model, "prompt": prompt, "size": size}
        if seed is not None:
            payload["seed"] = int(seed)
        data = self._post("/images/generations", payload)
        self._emit_usage(model, "image", 0, 0)
        img_b64 = data["data"][0]["b64_json"]
        return base64.b64decode(img_b64)

    def _generate_image_raw(
        self, prompt: str, negative_prompt: str | None, seed: int | None
    ) -> bytes:
        """Call the dedicated SDXL endpoint (honors seed + negative_prompt)."""
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "accept": "application/octet-stream",
        }
        payload: dict[str, Any] = {"prompt": prompt}
        if negative_prompt:
            payload["negative_prompt"] = negative_prompt
        if seed is not None:
            payload["seed"] = int(seed)
        resp = self._session.post(
            SDXL_RAW_URL, headers=headers, json=payload, timeout=self.timeout
        )
        if resp.status_code == 429:
            raise OVHEndpointsError(
                "429: rate limit reached (2/min anonymous, 400/min with a token)."
            )
        if not resp.ok:
            raise OVHEndpointsError(f"{resp.status_code}: {resp.text}")
        return resp.content

    @staticmethod
    def random_seed() -> int:
        """Return a fresh random seed (so it can be displayed and reused)."""
        return random.randint(0, 2**31 - 1)

    def save_image(self, prompt: str, path: str, **kwargs: Any) -> str:
        """Generate and save the image to disk. Returns the path."""
        img_bytes = self.generate_image(prompt, **kwargs)
        if Image is not None:
            Image.open(io.BytesIO(img_bytes)).save(path)
        else:
            with open(path, "wb") as fh:
                fh.write(img_bytes)
        return path


# Load tokens from hidden files as soon as the module is imported.
autoload_env()
