# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    Field,
    SecretStr,
    ValidationError,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from sift.kernel.sizes import GIGABYTE
from sift.kernel.thread_marks import waits_on_storage


def retired_variables_in_use() -> list[str]:
    return sorted(name for name in RETIRED_VARIABLES if name in os.environ)


class ConfigError(RuntimeError):
    pass


class _SharedDotEnvSource(PydanticBaseSettingsSource):
    def __init__(self, wrapped: PydanticBaseSettingsSource) -> None:
        super().__init__(wrapped.settings_cls)
        self._wrapped = wrapped

    def get_field_value(self, field: Any, field_name: str) -> Any:
        return self._wrapped.get_field_value(field, field_name)  # pragma: no cover

    def __call__(self) -> dict[str, Any]:
        known = set(self.settings_cls.model_fields)
        return {
            key: value
            for key, value in self._wrapped().items()
            if key in known or key.lower().startswith("sift_")
        }


MAX_WORKER_CONCURRENCY = 64


RETIRED_VARIABLES: dict[str, str] = {
    "SIFT_PUBLIC_BASE_URL": (
        "it never did anything, because every address Sift builds is relative and a proxy in "
        "front needs no telling. Nothing replaces it"
    ),
    "SIFT_SESSION_TTL_SECONDS": (
        "how long a sign-in lasts is a setting now, on the Privacy screen, in days. A number you "
        "can reach only by editing a file isn't a real choice in an app you install"
    ),
}


# quirk: The POSIX path /data is a valid path on Windows too

_WINDOWS = sys.platform == "win32"


def _windows_app_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Sift"


_VENDOR_SEARCH_DEPTH = 6


def _vendor_directories() -> list[Path]:
    here = Path(__file__).resolve()
    return [parent / "vendor" / "bin" for parent in here.parents[:_VENDOR_SEARCH_DEPTH]]


_CHECKOUT_DEPTH = 3


def checkout_dotenv(here: Path | None = None) -> Path | None:
    root = (here or Path(__file__).resolve()).parents[_CHECKOUT_DEPTH]
    return root / ".env" if (root / "pyproject.toml").is_file() else None


def vendored_tool(name: str) -> str:
    if not _WINDOWS:
        return name
    for root in _vendor_directories():
        candidate = root / f"{name}.exe"
        if candidate.exists():
            return str(candidate)
    if checkout_dotenv() is None:
        return str((vendor_folder() or _vendor_directories()[0]) / f"{name}.exe")
    return name


def vendor_folder() -> Path | None:
    if not _WINDOWS:
        return None
    for root in _vendor_directories():
        if root.is_dir():
            return root
    return None


LIBRARIES_FOLDER = "libraries"

LIBRARIES_MARK = "sift-libraries.json"

LIBRARIES_HOME = "sift-libraries-home.json"

MODELS_FOLDER = "models"


@waits_on_storage
def libraries_folder(data_dir: Path) -> Path:
    above = data_dir.parent.parent
    if (above / LIBRARIES_MARK).is_file():
        return above
    home = _home_named_beside(data_dir)
    if home is not None:
        return home
    return data_dir.parent / LIBRARIES_FOLDER


def _home_named_beside(data_dir: Path) -> Path | None:
    try:
        written = json.loads((data_dir.parent / LIBRARIES_HOME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    named = written.get("libraries") if isinstance(written, dict) else None
    if not isinstance(named, str) or not Path(named).is_absolute():
        return None
    home = Path(named)
    return home if (home / LIBRARIES_MARK).is_file() else None


def models_folder(data_dir: Path) -> Path:
    device = libraries_folder(data_dir).parent
    if device.parent == device:
        return data_dir / MODELS_FOLDER
    return device / MODELS_FOLDER


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SIFT_",
        env_file=checkout_dotenv(),
        env_file_encoding="utf-8",
        extra="forbid",
    )

    release_feed_url: str | None = None

    hold_optional_features: bool = False

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            _SharedDotEnvSource(dotenv_settings),
            file_secret_settings,
        )

    data_dir: Path = _windows_app_dir() / "data" if _WINDOWS else Path("/data")

    cache_dir: Path = _windows_app_dir() / "cache" if _WINDOWS else Path("/cache")

    transcode_cache_max_bytes: int = Field(default=5 * GIGABYTE, gt=0)

    transcode_cache_dir_override: Path | None = Field(
        default=None, alias="SIFT_TRANSCODE_CACHE_DIR"
    )
    quarantine_dir_override: Path | None = Field(default=None, alias="SIFT_QUARANTINE_DIR")

    cookie_secure: bool | None = None

    enable_docs: bool = False

    stop_on_stdin_eof: bool = False

    attention_fake_input_ms: int | None = Field(default=None, ge=0)

    attention_fake_used_ms: int | None = Field(default=None, ge=0)

    attention_fake_input_file: Path | None = None

    shell_url: str | None = None

    app_log_dir: Path | None = None

    shell_token: SecretStr | None = None

    worker_concurrency: int | None = Field(default=None, gt=0, le=MAX_WORKER_CONCURRENCY)

    gpu: Literal["auto", "cuda", "rocm"] = "auto"

    log_level: str = "INFO"

    log_unredacted: bool = False

    log_max_bytes: int = 10 * 1024 * 1024
    log_backups: int = 5

    ffmpeg_path: str = vendored_tool("ffmpeg")
    ffprobe_path: str = vendored_tool("ffprobe")

    webpinfo_path: str = vendored_tool("webpinfo")
    anim_dump_path: str = vendored_tool("anim_dump")

    host: str = "0.0.0.0" if not _WINDOWS else "127.0.0.1"  # noqa: S104

    port: int = Field(default=5171, gt=0, lt=65536)

    outside_host: str = "127.0.0.1"
    outside_port: int = Field(default=0, ge=0, lt=65536)

    @property
    def outside_listener_port(self) -> int:
        return self.outside_port or self.port + 1

    cors_allowed_origins: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def transcode_cache_dir(self) -> Path:
        return self.transcode_cache_dir_override or self.cache_dir / "transcode"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def quarantine_dir(self) -> Path:
        return self.quarantine_dir_override or self.data_dir / "quarantine"

    @property
    def models_dir(self) -> Path:
        return models_folder(self.data_dir)

    @property
    def cors_origins(self) -> tuple[str, ...]:
        return tuple(o.strip() for o in self.cors_allowed_origins.split(",") if o.strip())

    @property
    def managed_dirs(self) -> tuple[Path, ...]:
        return (
            self.data_dir,
            self.cache_dir,
            self.transcode_cache_dir,
            self.quarantine_dir,
            self.models_dir,
        )

    @model_validator(mode="before")
    @classmethod
    def _reject_unknown_variables(cls, data: Any) -> Any:
        known = {field.alias or f"SIFT_{name.upper()}" for name, field in cls.model_fields.items()}
        unknown = sorted(
            k
            for k in os.environ
            if k.startswith("SIFT_") and k not in known and k not in RETIRED_VARIABLES
        )
        if unknown:
            raise ValueError(
                f"{', '.join(unknown)} isn't a setting Sift recognizes. Check it for a typo. "
                f"The settings are: {', '.join(sorted(known))}."
                if len(unknown) == 1
                else f"These aren't settings Sift recognizes. Check them for typos: "
                f"{', '.join(unknown)}. The settings are: {', '.join(sorted(known))}."
            )
        return data

    @field_validator("log_level", mode="before")
    @classmethod
    def _check_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        level = str(value).upper()
        if level not in allowed:
            raise ValueError(
                f"SIFT_LOG_LEVEL is '{value}', which isn't a log level. "
                f"Use one of: {', '.join(sorted(allowed))}."
            )
        return level

    @field_validator("gpu", mode="before")
    @classmethod
    def _check_gpu(cls, value: str) -> str:
        allowed = {"auto", "cuda", "rocm"}
        choice = str(value).lower()
        if choice not in allowed:
            raise ValueError(
                f"SIFT_GPU is '{value}', which Sift doesn't recognize. "
                f"Use one of: {', '.join(sorted(allowed))}."
            )
        return choice

    @field_validator("cors_allowed_origins")
    @classmethod
    def _reject_cors_wildcard(cls, value: str) -> str:
        origins = [o.strip() for o in value.split(",") if o.strip()]
        if "*" in origins:
            raise ValueError(
                "SIFT_CORS_ALLOWED_ORIGINS must not be '*'. A wildcard that also carries the login "
                "cookie would let any website act as the logged-in user. List the exact origins "
                "that need cross-origin access, or leave it empty to allow none."
            )
        return value


def ensure_directories(settings: Settings) -> None:
    for directory in settings.managed_dirs:
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(
                f"Sift can't create the folder {directory} ({exc.strerror}).\n"
                "Check that the drive or network folder it's on is connected, and that you're "
                "allowed to write to it."
            ) from exc

        try:
            with tempfile.NamedTemporaryFile(dir=directory):
                pass
        except OSError as exc:
            raise ConfigError(
                f"Sift can see the folder {directory} but can't write to it "
                f"({exc.strerror}).\n"
                "It's most likely mounted read-only, out of space, or owned by a different "
                "user than the one Sift runs as."
            ) from exc


def _explain(error: ValidationError) -> str:
    lines = []
    for err in error.errors():
        message = err["msg"].removeprefix("Value error, ")

        if not err["loc"]:
            lines.append(f"  - {message}")
            continue

        location = err["loc"][0]
        variable = str(location)
        if not variable.startswith("SIFT_"):
            variable = f"SIFT_{variable}".upper()

        if err["type"] == "extra_forbidden":
            message = f"{variable} isn't a setting Sift recognizes. Check it for a typo."
        elif not message.startswith("SIFT_"):
            message = f"{variable}: {message}"

        lines.append(f"  - {message}")

    return "\n".join(lines)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(
            "Sift couldn't start because a setting is wrong.\n\n"
            f"{_explain(exc)}\n\n"
            "These come from your .env file, or from the environment Sift was started in."
        ) from exc


_ENV_REDACTED = "[redacted]"
_SECRET_ENV_MARKERS = (
    "KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "PWD",
    "CREDENTIAL",
    "PASSPHRASE",
)


def _is_secret_env_name(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in _SECRET_ENV_MARKERS)


def describe_environment() -> dict[str, str]:
    return {
        k: (_ENV_REDACTED if _is_secret_env_name(k) else v)
        for k, v in sorted(os.environ.items())
        if k.startswith("SIFT_")
    }
