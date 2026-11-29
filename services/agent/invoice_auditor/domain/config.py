"""Loaders for the YAML configuration in CONFIG_DIR.

Files are re-read when their modification time changes, so editing rules.yaml on the
mounted volume takes effect on the next invoice without a restart ("dynamic rules").
"""

import threading
from pathlib import Path
from typing import Any

import yaml

_lock = threading.Lock()
_cache: dict[Path, tuple[float, Any]] = {}


def load_yaml(path: Path) -> Any:
    mtime = path.stat().st_mtime
    with _lock:
        cached = _cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    with _lock:
        _cache[path] = (mtime, data)
    return data


class ConfigStore:
    def __init__(self, config_dir: Path) -> None:
        self.config_dir = config_dir

    def _file(self, name: str) -> Any:
        return load_yaml(self.config_dir / name)

    @property
    def rules(self) -> dict[str, Any]:
        return self._file("rules.yaml")

    @property
    def agents(self) -> dict[str, Any]:
        return self._file("agents.yaml")["agents"]

    @property
    def guardrails(self) -> dict[str, Any]:
        return self._file("guardrails.yaml")

    @property
    def field_labels(self) -> dict[str, Any]:
        return self._file("field_labels.yaml")

    @property
    def glossary(self) -> dict[str, dict[str, str]]:
        data = self._file("glossary.yaml")
        return {k: v for k, v in data.items() if isinstance(v, dict)}

    def prompt(self, name: str) -> dict[str, Any]:
        return self._file(f"prompts/{name}.yaml")
