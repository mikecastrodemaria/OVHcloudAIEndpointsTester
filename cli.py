"""Command-line interface for OVHcloud AI Endpoints.

Two routes via --provider:
    ovh : direct OVH endpoint (text, vision, image). Token OVH_AI_ENDPOINTS_ACCESS_TOKEN.
    hf  : HuggingFace router (text, vision). Token HF_TOKEN.

The token is read from the environment or a hidden file (.env). Store one with:
    python cli.py login                 # prompts, saves the OVH token
    python cli.py login --provider hf   # saves the HF token

Examples:
    python cli.py models
    python cli.py models --filter free
    python cli.py image "an astronaut cat on the moon, 4k" -o cat.png
    python cli.py chat "Explain photosynthesis in one sentence."
    python cli.py chat "Capital of France?" --provider hf --model openai/gpt-oss-120b
    python cli.py chat "Describe the image." --provider hf \
        --model Qwen/Qwen2.5-VL-72B-Instruct --image-url https://example/photo.jpg
"""

from __future__ import annotations

import argparse
import csv
import sys
from getpass import getpass

import usage
from ovh_client import (
    PROVIDERS,
    OVHEndpointsClient,
    OVHEndpointsError,
    filter_models,
    price_label,
    save_token,
)


def cmd_login(args: argparse.Namespace) -> None:
    env_name = PROVIDERS[args.provider]["token_env"]
    value = args.token or getpass(f"{env_name}: ")
    if not value:
        print("No token provided.", file=sys.stderr)
        raise SystemExit(1)
    path = save_token(value, env_name)
    print(f"Token saved to {path} (chmod 600). It will load automatically next time.")


def cmd_models(client: OVHEndpointsClient, args: argparse.Namespace) -> None:
    for model_id in filter_models(client.list_models(), args.filter):
        print(f"{model_id}  -  {price_label(model_id)}")


def cmd_image(client: OVHEndpointsClient, args: argparse.Namespace) -> None:
    path = client.save_image(
        args.prompt, path=args.output, model=args.model, size=args.size,
        seed=args.seed, negative_prompt=args.negative_prompt, raw=args.raw,
    )
    print(f"Image saved: {path}")
    if args.raw:
        print("Endpoint: dedicated SDXL (negative_prompt supported).")
    if args.seed is not None:
        print(f"Seed sent: {args.seed}  (note: OVH SDXL does not reproduce identical images)")


def cmd_chat(client: OVHEndpointsClient, args: argparse.Namespace) -> None:
    if args.no_stream:
        print(client.chat(
            args.prompt, model=args.model, system=args.system,
            temperature=args.temperature, max_tokens=args.max_tokens,
            image_url=args.image_url,
        ))
        return
    for chunk in client.chat_stream(
        args.prompt, model=args.model, system=args.system,
        temperature=args.temperature, max_tokens=args.max_tokens,
        image_url=args.image_url,
    ):
        print(chunk, end="", flush=True)
    print()


def cmd_batch(client: OVHEndpointsClient, args: argparse.Namespace) -> None:
    with open(args.input, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        print("Empty CSV.", file=sys.stderr)
        raise SystemExit(1)
    if args.column not in rows[0]:
        print(f"Column {args.column!r} not found. Columns: {list(rows[0])}", file=sys.stderr)
        raise SystemExit(1)

    out_field = "response"
    fieldnames = list(rows[0].keys()) + ([out_field] if out_field not in rows[0] else [])
    with open(args.output, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for i, row in enumerate(rows, 1):
            prompt = row[args.column]
            try:
                row[out_field] = client.chat(
                    prompt, model=args.model, system=args.system,
                    temperature=args.temperature, max_tokens=args.max_tokens,
                )
            except OVHEndpointsError as exc:
                row[out_field] = f"ERROR: {exc}"
            writer.writerow(row)
            print(f"[{i}/{len(rows)}] done", file=sys.stderr)
    print(f"Wrote {len(rows)} rows to {args.output}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="CLI client for OVHcloud AI Endpoints (text, vision, image)."
    )
    parser.add_argument(
        "--provider", choices=["ovh", "hf"], default="ovh",
        help="Access route: ovh (direct) or hf (HuggingFace router). Default: ovh",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", help="Save a token into a hidden file")
    p_login.add_argument("--token", default=None, help="Token value (otherwise prompted)")
    p_login.set_defaults(func=cmd_login, needs_client=False)

    p_models = sub.add_parser("models", help="List available models with pricing")
    p_models.add_argument(
        "--filter", choices=["all", "free", "paid"], default="all",
        help="Show all models, only free, or only paid. Default: all",
    )
    p_models.set_defaults(func=cmd_models, needs_client=True)

    p_image = sub.add_parser("image", help="Generate an image (ovh route only)")
    p_image.add_argument("prompt", help="Image description")
    p_image.add_argument("-o", "--output", default="image.png", help="Output file (default: image.png)")
    p_image.add_argument("--model", default="stable-diffusion-xl-base-v10", help="Image model")
    p_image.add_argument("--size", default="1024x1024",
                        help="Allowed: 256x256, 512x512, 1024x1024, 1024x1536, "
                             "1536x1024, 1792x1024, 1024x1792, auto")
    p_image.add_argument("--seed", type=int, default=None,
                        help="Seed sent to the backend (OVH SDXL does not honor it yet)")
    p_image.add_argument("--negative-prompt", default=None, dest="negative_prompt",
                        help="What to avoid; requires --raw (dedicated SDXL endpoint)")
    p_image.add_argument("--raw", action="store_true",
                        help="Use the dedicated SDXL endpoint (enables negative_prompt)")
    p_image.set_defaults(func=cmd_image, needs_client=True)

    p_chat = sub.add_parser("chat", help="Generate text or query an image (VLM)")
    p_chat.add_argument("prompt", help="Your message")
    p_chat.add_argument("--model", default="Mistral-7B-Instruct-v0.3", help="LLM/VLM model")
    p_chat.add_argument("--system", default=None, help="Optional system message")
    p_chat.add_argument("--image-url", default=None, dest="image_url",
                        help="Image URL for a vision (VLM) model")
    p_chat.add_argument("--temperature", type=float, default=0.7)
    p_chat.add_argument("--max-tokens", type=int, default=512, dest="max_tokens")
    p_chat.add_argument("--no-stream", action="store_true", help="Disable streaming output")
    p_chat.set_defaults(func=cmd_chat, needs_client=True)

    p_batch = sub.add_parser("batch", help="Run a CSV of prompts through a chat model")
    p_batch.add_argument("input", help="Input CSV path")
    p_batch.add_argument("-o", "--output", default="batch_output.csv", help="Output CSV path")
    p_batch.add_argument("--column", default="prompt", help="Column holding the prompt (default: prompt)")
    p_batch.add_argument("--model", default="Mistral-7B-Instruct-v0.3", help="LLM model")
    p_batch.add_argument("--system", default=None, help="Optional system message applied to every row")
    p_batch.add_argument("--temperature", type=float, default=0.7)
    p_batch.add_argument("--max-tokens", type=int, default=512, dest="max_tokens")
    p_batch.set_defaults(func=cmd_batch, needs_client=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "needs_client", True):
            client = OVHEndpointsClient(provider=args.provider, on_usage=usage.log_event)
            args.func(client, args)
        else:
            args.func(args)
    except OVHEndpointsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
