from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "coach" / "static"
LOOPBACK = "127.0.0.1"


def local_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Personal Learning Coach"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Personal Learning Coach"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "personal-learning-coach"


@dataclass(frozen=True)
class ModelConfig:
    provider: str = "mock"
    base_url: str | None = None
    model_id: str | None = None
    api_key_env: str | None = None
    allow_lan: bool = False
    timeout_seconds: float = 180
    temperature: float = 0.2
    max_tokens: int = 750
    structured_outputs: bool = True

    def __post_init__(self):
        if type(self.allow_lan) is not bool or type(self.structured_outputs) is not bool:
            raise ValueError("model.allow_lan and model.structured_outputs must be booleans")
        if self.api_key_env is not None and (
            not isinstance(self.api_key_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.api_key_env)
        ):
            raise ValueError("model.api_key_env must name an environment variable")


@dataclass(frozen=True)
class SpeechConfig:
    backend: str = "disabled"
    model: str | None = None
    whisper_cli: str = "whisper-cli"
    ffmpeg: str = "ffmpeg"
    timeout_seconds: float = 180
    max_upload_bytes: int = 50 * 1024 * 1024
    max_duration_seconds: int = 600
    pause_seconds: float = 2
    fillers: tuple[str, ...] = ("um", "uh", "erm", "you know")

    def __post_init__(self):
        if self.backend not in {"disabled", "mock", "whisper.cpp"}:
            raise ValueError("speech.backend must be disabled, mock, or whisper.cpp")
        if not all(value > 0 for value in (
            self.timeout_seconds, self.max_upload_bytes, self.max_duration_seconds, self.pause_seconds
        )):
            raise ValueError("Speech limits must be positive")
        if not isinstance(self.fillers, (list, tuple)) or any(
            not isinstance(phrase, str) or not phrase.strip() for phrase in self.fillers
        ):
            raise ValueError("speech.fillers must be an array of nonempty phrases")


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=local_data_dir)
    port: int = 8000
    model: ModelConfig = field(default_factory=ModelConfig)
    speech: SpeechConfig = field(default_factory=SpeechConfig)

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("app.port must be an integer between 1 and 65535")
        static = STATIC.resolve()
        for path in (self.data_dir, self.data_dir / "coach.sqlite3", self.data_dir / "recordings"):
            if path.resolve().is_relative_to(static):
                raise ValueError("Keep the application data directory and its contents outside the served static directory")

    @classmethod
    def load(cls) -> "Settings":
        selected = os.environ.get("COACH_CONFIG")
        path = Path(selected).expanduser() if selected else ROOT / "coach.local.toml"
        if selected or path.exists():
            with path.open("rb") as config_file:
                config = tomllib.load(config_file)
        else:
            config = {}
        app = config.get("app", {})
        if set(config) - {"app", "model", "speech"}:
            raise ValueError("Configuration supports only app, model and speech sections")
        if not isinstance(app, dict) or set(app) - {"data_dir", "port"}:
            raise ValueError("The app section supports only data_dir and port")
        return cls(
            data_dir=Path(app.get("data_dir", local_data_dir())).expanduser(),
            port=app.get("port", 8000),
            model=ModelConfig(**config.get("model", {})),
            speech=SpeechConfig(**config.get("speech", {})),
        )
