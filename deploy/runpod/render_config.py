"""Render ``config.toml`` for a Runpod Serverless worker from environment variables.

Runpod injects Secrets into the container as environment variables at start
time, so the image never contains credentials. This script builds the config
in three layers, later layers winning:

1. ``config.example.toml`` (defaults shipped with the repository).
2. ``MPT_CONFIG_TOML`` (a whole TOML document) or ``MPT_CONFIG_TOML_B64``
   (the same document, base64-encoded). Tables are merged key by key.
3. One variable per key: ``MPT_CONFIG__<KEY>`` for top-level keys and
   ``MPT_CONFIG__<SECTION>__<KEY>`` for keys inside a table, for example
   ``MPT_CONFIG__APP__OPENAI_API_KEY`` -> ``[app] openai_api_key``.

Finally ``listen_host`` is forced to ``0.0.0.0`` and ``listen_port`` to
``$PORT`` (Runpod load balancer default ``80``).

Values are never printed. The log lists only which config keys were set.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

import toml

ENV_PREFIX = "MPT_CONFIG__"
WHOLE_TOML_ENV = "MPT_CONFIG_TOML"
WHOLE_TOML_B64_ENV = "MPT_CONFIG_TOML_B64"
DEFAULT_PORT = 80

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigEnvError(ValueError):
    """Raised for malformed configuration variables. Never carries values."""


def _log(message: str) -> None:
    print(f"[runpod-config] {message}", file=sys.stderr, flush=True)


def deep_merge(base: dict, override: Mapping) -> dict:
    """Merge ``override`` into ``base`` recursively and return ``base``."""
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def coerce_value(raw: str, current: Any, name: str) -> Any:
    """Convert an environment string to the type of the existing config value.

    Keys that do not exist in the base config stay strings. ``name`` is the
    variable name used in error messages; the value itself is never included.
    """
    if isinstance(current, bool):
        lowered = raw.strip().lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ConfigEnvError(f"{name} must be a boolean (true/false)")
    if isinstance(current, int):
        try:
            return int(raw.strip())
        except ValueError:
            raise ConfigEnvError(f"{name} must be an integer") from None
    if isinstance(current, float):
        try:
            return float(raw.strip())
        except ValueError:
            raise ConfigEnvError(f"{name} must be a number") from None
    if isinstance(current, list):
        stripped = raw.strip()
        if stripped.startswith("["):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                raise ConfigEnvError(f"{name} is not a valid JSON array") from None
        return [item.strip() for item in raw.split(",") if item.strip()]
    return raw


def _load_whole_toml(environ: Mapping[str, str]) -> dict:
    text = environ.get(WHOLE_TOML_ENV, "")
    source = WHOLE_TOML_ENV
    encoded = environ.get(WHOLE_TOML_B64_ENV, "")
    if encoded:
        if text:
            raise ConfigEnvError(
                f"set only one of {WHOLE_TOML_ENV} and {WHOLE_TOML_B64_ENV}"
            )
        try:
            text = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            raise ConfigEnvError(
                f"{WHOLE_TOML_B64_ENV} is not valid base64-encoded UTF-8"
            ) from None
        source = WHOLE_TOML_B64_ENV
    if not text.strip():
        return {}
    try:
        data = toml.loads(text)
    except toml.TomlDecodeError:
        # The decoder message can quote the offending line, which may hold a
        # secret, so only the variable name is reported.
        raise ConfigEnvError(f"{source} is not valid TOML") from None
    _log(f"merged {source}")
    return data


def apply_env_overrides(config: dict, environ: Mapping[str, str]) -> list[str]:
    """Apply ``MPT_CONFIG__*`` variables and return the dotted keys that were set."""
    applied = []
    for name in sorted(environ):
        if not name.startswith(ENV_PREFIX):
            continue
        parts = [part.lower() for part in name[len(ENV_PREFIX) :].split("__")]
        if len(parts) not in (1, 2) or not all(parts):
            raise ConfigEnvError(
                f"{name} must look like {ENV_PREFIX}<KEY> or "
                f"{ENV_PREFIX}<SECTION>__<KEY>"
            )
        if len(parts) == 1:
            table = config
        else:
            section = parts[0]
            table = config.setdefault(section, {})
            if not isinstance(table, dict):
                raise ConfigEnvError(f"{name}: '{section}' is not a config table")
        key = parts[-1]
        if isinstance(table.get(key), dict):
            raise ConfigEnvError(f"{name}: '{key}' is a table, not a value")
        table[key] = coerce_value(environ[name], table.get(key), name)
        applied.append(".".join(parts))
    return applied


def resolve_port(environ: Mapping[str, str]) -> int:
    raw = environ.get("PORT", "").strip() or str(DEFAULT_PORT)
    try:
        port = int(raw)
    except ValueError:
        raise ConfigEnvError("PORT must be an integer") from None
    if not 0 < port < 65536:
        raise ConfigEnvError("PORT must be between 1 and 65535")
    return port


def build_config(base: dict, environ: Mapping[str, str]) -> tuple[dict, list[str]]:
    config = deep_merge(base, _load_whole_toml(environ))
    applied = apply_env_overrides(config, environ)
    config["listen_host"] = "0.0.0.0"
    config["listen_port"] = resolve_port(environ)
    return config, applied


def write_private(path: Path, content: str) -> None:
    """Atomically write ``content`` readable only by the current user."""
    fd, temp_path = tempfile.mkstemp(prefix=".config-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(temp_path, path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--example", type=Path, default=root / "config.example.toml")
    parser.add_argument("--output", type=Path, default=root / "config.toml")
    args = parser.parse_args(argv)

    base = toml.load(args.example) if args.example.is_file() else {}
    try:
        config, applied = build_config(base, os.environ)
    except ConfigEnvError as error:
        _log(f"error: {error}")
        return 1

    write_private(args.output, toml.dumps(config))
    _log(
        f"wrote {args.output} (listen 0.0.0.0:{config['listen_port']}); "
        f"keys from {ENV_PREFIX}*: {', '.join(applied) if applied else 'none'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
