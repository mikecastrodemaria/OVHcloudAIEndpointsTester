"""Streamlit web interface for OVHcloud AI Endpoints.

Run:
    streamlit run app.py

Two routes: "ovh" (direct endpoint: text/vision/image) or
"hf" (HuggingFace router: text/vision). The token is read from the
matching environment variable, or typed in the sidebar.
"""

from __future__ import annotations

import io
import os
import threading
import time

import pandas as pd
import streamlit as st

import usage

from ovh_client import (
    KNOWN_MODELS,
    PROVIDERS,
    OVHEndpointsClient,
    OVHEndpointsError,
    CHAT_CATEGORIES,
    filter_models,
    model_category,
    model_option_label,
    models_in_category,
    save_token,
)

# Common aspect ratios for SDXL, mapped to sizes the OVH endpoint accepts
# (256x256, 512x512, 1024x1024, 1024x1536, 1536x1024, 1792x1024, 1024x1792, auto).
ASPECT_RATIOS = {
    "1:1 square (1024x1024)": "1024x1024",
    "2:3 portrait (1024x1536)": "1024x1536",
    "3:2 landscape (1536x1024)": "1536x1024",
    "16:9 wide (1792x1024)": "1792x1024",
    "9:16 tall (1024x1792)": "1024x1792",
    "Small square (512x512)": "512x512",
    "Auto": "auto",
}

# Rough estimate (seconds) used only to animate the image progress bar.
IMAGE_ESTIMATE_SECONDS = 20.0

st.set_page_config(page_title="OVH AI Endpoints", page_icon="*", layout="centered")
st.title("OVHcloud AI Endpoints")
st.caption("Test text-to-image, text-to-text and vision through one endpoint.")


def model_picker(label: str, candidates: list[str], key: str) -> str:
    """Render a tier filter + a model selectbox showing the price tag."""
    tier = st.radio(
        "Filter",
        options=["all", "free", "paid"],
        format_func=str.capitalize,
        horizontal=True,
        key=f"{key}_tier",
    )
    options = filter_models(candidates, tier)
    if not options:
        st.warning("No model matches this filter.")
        return ""
    return st.selectbox(label, options, format_func=model_option_label, key=key)


# -- Sidebar: route, token, models ----------------------------------------
with st.sidebar:
    st.header("Configuration")
    provider = st.radio(
        "Access route",
        options=list(PROVIDERS),
        format_func=lambda p: {"ovh": "OVH direct", "hf": "HuggingFace"}[p],
        help="OVH: text, vision and image. HF: text and vision only.",
    )
    st.subheader("API tokens")
    st.caption("Tokens are stored in the project local .env file (chmod 600, ignored by git).")

    # Friendly name + where to get the token, per provider.
    PROVIDER_UI = {
        "ovh": ("OVHcloud", "AI Endpoints access key, from the OVHcloud Public Cloud console."),
        "hf": ("HuggingFace", "Token from huggingface.co > Settings > Access Tokens."),
    }

    token_values: dict[str, str] = {}
    for prov, conf in PROVIDERS.items():
        env = conf["token_env"]
        name, help_text = PROVIDER_UI.get(prov, (prov, ""))
        is_active = prov == provider
        stored = bool(os.getenv(env))
        status = "Stored" if stored else "Not set"
        badge = "  -  in use" if is_active else ""
        token_values[prov] = st.text_input(
            f"{name} token{badge}",
            value=os.getenv(env, ""),
            type="password",
            key=f"tok_{prov}",
            help=help_text,
            placeholder=f"Paste your {name} token",
        )
        col_btn, col_status = st.columns([1, 2])
        with col_btn:
            if st.button("Save", key=f"save_{prov}", use_container_width=True):
                if token_values[prov]:
                    path = save_token(token_values[prov], env)
                    st.success(f"{name} token saved to the project .env: {path}")
                else:
                    st.warning("Enter a token first.")
        with col_status:
            st.caption(f"Status: {status}")
        st.divider()

    token_env = PROVIDERS[provider]["token_env"]
    token = token_values[provider]

    client: OVHEndpointsClient | None = None
    if token:
        try:
            client = OVHEndpointsClient(provider=provider, token=token, on_usage=usage.log_event)
        except OVHEndpointsError as exc:
            st.error(str(exc))

    if client and st.button("Refresh model list"):
        try:
            st.session_state["models"] = client.list_models()
        except OVHEndpointsError as exc:
            st.error(str(exc))

models = st.session_state.get("models")

if not token:
    st.info("Enter your token in the sidebar to start.")
    st.stop()
if client is None:
    st.stop()

supports_image = PROVIDERS[provider]["supports_image"]
chat_models = (models or []) or KNOWN_MODELS[provider]["chat"]
tabs = st.tabs(["Image (text-to-image)", "Chat / Vision", "Batch (CSV)", "Usage"])

# -- Image tab ------------------------------------------------------------
with tabs[0]:
    if not supports_image:
        st.warning("The HuggingFace route does not offer image generation. "
                   "Switch to the OVH direct route.")
    else:
        image_models = (models or []) or KNOWN_MODELS[provider]["image"]
        model = model_picker("Image model", image_models, key="img_model")
        # Aspect ratio shown only here, for image models.
        ratio_label = st.selectbox("Aspect ratio", list(ASPECT_RATIOS), key="img_ratio")
        size = ASPECT_RATIOS[ratio_label]
        prompt = st.text_area(
            "Prompt",
            value="Photo of a hippopotamus in a suit drinking a matcha latte, 4k",
            key="img_prompt",
        )
        use_raw = st.checkbox(
            "Use dedicated SDXL endpoint (enables negative prompt)",
            value=False, key="img_raw",
        )
        negative_prompt = ""
        if use_raw:
            negative_prompt = st.text_input(
                "Negative prompt (what to avoid)", value="blurry, low quality",
                key="img_negprompt",
            )
        seed = st.number_input(
            "Seed", min_value=0, max_value=2**31 - 1, value=42, step=1, key="img_seed",
            help="Sent to the backend. Note: OVH SDXL does not currently reproduce identical images from a seed.",
        )
        if st.button("Generate image", key="img_btn") and model:
            result: dict[str, object] = {}

            def _worker() -> None:
                try:
                    result["bytes"] = client.generate_image(
                        prompt, model=model, size=size, seed=int(seed),
                        negative_prompt=negative_prompt or None, raw=use_raw,
                    )
                except Exception as exc:  # noqa: BLE001
                    result["error"] = exc

            worker = threading.Thread(target=_worker)
            worker.start()

            bar = st.progress(0)
            status = st.empty()
            start = time.time()
            while worker.is_alive():
                elapsed = time.time() - start
                pct = min(95, int(elapsed / IMAGE_ESTIMATE_SECONDS * 100))
                bar.progress(pct)
                status.text(f"Generating... {elapsed:0.1f}s elapsed (~{IMAGE_ESTIMATE_SECONDS:.0f}s typical)")
                time.sleep(0.2)
            worker.join()
            bar.progress(100)
            status.text(f"Done in {time.time() - start:0.1f}s")

            if "error" in result:
                st.error(str(result["error"]))
            else:
                img_bytes = result["bytes"]
                st.image(img_bytes, caption=prompt)
                endpoint = "dedicated SDXL" if use_raw else "OpenAI route"
                st.caption(f"Endpoint: {endpoint}. Seed sent: {int(seed)} "
                           f"(OVH SDXL does not reproduce identical images from a seed).")
                st.download_button("Download", img_bytes, file_name="image.png", mime="image/png")

# -- Chat / Vision tab ----------------------------------------------------
with tabs[1]:
    # Use-case selector (mirrors the OVH catalog: LLM, Reasoning, Visual, Code).
    present = [c for c in CHAT_CATEGORIES if any(model_category(m) == c for m in chat_models)]
    use_cases = ["All"] + present
    st.markdown("**Select your use case**")
    use_case = st.radio(
        "Use case", use_cases, horizontal=True,
        label_visibility="collapsed", key="chat_usecase",
    )
    scoped = models_in_category(chat_models, use_case)
    model = model_picker("Model selection", scoped, key="chat_model")
    system = st.text_input("System message (optional)", key="chat_system")
    image_url = st.text_input("Image URL (optional, for a vision model)", key="chat_image_url")
    temperature = st.slider("Temperature", 0.0, 1.5, 0.7, 0.1, key="chat_temp")
    prompt = st.text_area("Your message", key="chat_prompt")
    if st.button("Send", key="chat_btn") and prompt and model:
        try:
            stream = client.chat_stream(
                prompt,
                model=model,
                system=system or None,
                temperature=temperature,
                image_url=image_url or None,
            )
            st.write_stream(stream)
        except OVHEndpointsError as exc:
            st.error(str(exc))


# -- Batch tab ------------------------------------------------------------
with tabs[2]:
    st.write("Upload a CSV, choose the prompt column, run a model over every row.")
    bmodel = model_picker("Model", chat_models, key="batch_model")
    bsystem = st.text_input("System message applied to every row (optional)", key="batch_system")
    uploaded = st.file_uploader("CSV file", type=["csv"], key="batch_file")
    if uploaded is not None:
        df = pd.read_csv(uploaded)
        st.caption(f"{len(df)} rows, columns: {', '.join(df.columns)}")
        column = st.selectbox("Prompt column", list(df.columns), key="batch_column")
        if st.button("Run batch", key="batch_run") and bmodel:
            responses = []
            progress = st.progress(0)
            for i, value in enumerate(df[column].astype(str).tolist(), 1):
                try:
                    responses.append(client.chat(value, model=bmodel, system=bsystem or None))
                except OVHEndpointsError as exc:
                    responses.append(f"ERROR: {exc}")
                progress.progress(i / len(df))
            df["response"] = responses
            st.dataframe(df, use_container_width=True)
            csv_bytes = df.to_csv(index=False).encode("utf-8")
            st.download_button("Download results CSV", csv_bytes,
                               file_name="batch_output.csv", mime="text/csv")

# -- Usage tab ------------------------------------------------------------
with tabs[3]:
    st.write("Local usage and estimated cost (logged to a private SQLite file).")
    totals = usage.overall()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Calls", totals["calls"])
    c2.metric("Input tokens", f"{totals['input_tokens']:,}")
    c3.metric("Output tokens", f"{totals['output_tokens']:,}")
    c4.metric("Est. cost", f"EUR {totals['cost_eur']:.4f}")

    rows = usage.by_model()
    if rows:
        st.subheader("By model")
        st.dataframe(pd.DataFrame(rows), use_container_width=True)
        days = usage.by_day()
        if days:
            st.subheader("Estimated cost per day")
            chart_df = pd.DataFrame(days).set_index("day")[["cost_eur"]]
            st.bar_chart(chart_df)
    else:
        st.info("No usage logged yet. Run a chat or generate an image first.")
    st.caption("Cost is an estimate from catalog pricing. Free models and images count as 0.")
