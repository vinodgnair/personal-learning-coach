import sys

from .config import LOOPBACK, Settings


def service_messages(settings):
    import os
    from pathlib import Path
    import shutil
    from .openai_compatible import OpenAICompatibleEvaluator

    messages = []
    speech = settings.speech
    if speech.backend == "whisper.cpp":
        for key, executable in (("ffmpeg", speech.ffmpeg), ("whisper_cli", speech.whisper_cli)):
            if not shutil.which(executable):
                messages.append(f"Speech unavailable: set speech.{key} to an installed executable. Use text or manual transcripts.")
        if not speech.model or not Path(speech.model).expanduser().is_file():
            messages.append("Speech unavailable: set speech.model to the verified local GGML file. Use text or manual transcripts.")
        if not messages:
            messages.append("Speech dependencies found; verify transcription with a recording.")
    else:
        messages.append(f"Speech backend: {speech.backend}. Text and manual transcripts are available.")
    if settings.model.provider == "openai-compatible":
        key = settings.model.api_key_env
        if key and not os.environ.get(key):
            messages.append("Model unavailable: set the environment variable named by model.api_key_env. Save answers for retry or manual review.")
        elif OpenAICompatibleEvaluator(settings.model).health() == "ready":
            messages.append("Configured model is ready.")
        else:
            messages.append("Model unavailable: check the local server, model.base_url, model.model_id and authentication. Save answers for retry or manual review.")
    else:
        messages.append("Model backend: mock (simulated feedback).")
    return messages


def main() -> None:
    try:
        import uvicorn
        from .api import create_app
    except ImportError as error:
        sys.exit(f"Coach dependency missing: {error.name}. Activate the approved application environment and install the hashed requirements.txt as described in README.md.")
    try:
        settings = Settings.load()
        app = create_app(settings)
        for message in service_messages(settings):
            print(message, flush=True)
    except (TypeError, ValueError, OSError) as error:
        sys.exit(f"Coach configuration error: {error}")
    print(f"Coach URL: http://{LOOPBACK}:{settings.port}", flush=True)
    uvicorn.run(app, host=LOOPBACK, port=settings.port, proxy_headers=False)


if __name__ == "__main__":
    main()
