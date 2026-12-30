from collections.abc import Iterator
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
from typing import Any

from modules.base import ModuleMeta, validate_slug

DEFAULT_MODULES_DIR = Path(__file__).resolve().parent.parent / "sport_modules"
ENV_MODULES_DIR = "FLASHSCORE_MODULES_DIR"


def resolve_modules_dir(modules_dir: Path | str | None = None) -> Path:
    if modules_dir is not None:
        return Path(modules_dir).expanduser().resolve()
    env_value = os.environ.get(ENV_MODULES_DIR)
    if env_value:
        return Path(env_value).expanduser().resolve()
    return DEFAULT_MODULES_DIR


class ModuleStore:
    """Single owner of on-disk persistence for agent-authored sport modules."""

    def __init__(self, root_dir: Path | str | None = None) -> None:
        self.root_dir = resolve_modules_dir(root_dir)
        self._thread_lock = threading.RLock()
        self._lock_state = threading.local()

    def module_dir(self, sport: str, module_id: str) -> Path:
        clean_sport = validate_slug(sport, "sport")
        clean_module_id = validate_slug(module_id, "module_id")
        target = (self.root_dir / clean_sport / clean_module_id).resolve()
        root_resolved = self.root_dir.resolve()
        if not str(target).startswith(str(root_resolved) + os.sep):
            raise ValueError("Resolved module path escapes modules root directory")
        return target

    def list_entries(self) -> list[tuple[str, str, Path]]:
        if not self.root_dir.exists():
            return []
        entries: list[tuple[str, str, Path]] = []
        for sport_dir in sorted(self.root_dir.iterdir()):
            if not sport_dir.is_dir() or sport_dir.name.startswith("."):
                continue
            for mod_dir in sorted(sport_dir.iterdir()):
                if not mod_dir.is_dir() or mod_dir.name.startswith("."):
                    continue
                if (mod_dir / "module.py").is_file():
                    entries.append((sport_dir.name, mod_dir.name, mod_dir))
        return entries

    def exists(self, sport: str, module_id: str) -> bool:
        return (self.module_dir(sport, module_id) / "module.py").is_file()

    def read_code(self, sport: str, module_id: str) -> str:
        path = self.module_dir(sport, module_id) / "module.py"
        if not path.is_file():
            raise FileNotFoundError(f"Custom module '{sport}/{module_id}' not found")
        return path.read_text(encoding="utf-8")

    def read_meta(self, sport: str, module_id: str) -> dict[str, Any] | None:
        path = self.module_dir(sport, module_id) / "meta.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def read_fixture(self, sport: str, module_id: str) -> str | None:
        path = self.module_dir(sport, module_id) / "fixture.html"
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Acquires a re-entrant thread + cross-process exclusive lock for this modules directory."""
        depth = getattr(self._lock_state, "depth", 0)
        if depth > 0:
            self._lock_state.depth = depth + 1
            try:
                yield
            finally:
                self._lock_state.depth = depth
            return

        with self._thread_lock:
            self.root_dir.mkdir(parents=True, exist_ok=True)
            lock_path = self.root_dir / ".registry.lock"
            with open(lock_path, "a+", encoding="utf-8") as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                self._lock_state.depth = 1
                try:
                    yield
                finally:
                    self._lock_state.depth = 0
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def write(
        self,
        meta: ModuleMeta,
        code: str,
        fixture_html: str | None = None,
        *,
        overwrite: bool = True,
    ) -> Path:
        with self.locked():
            if not overwrite and self.exists(meta.sport, meta.module_id):
                raise FileExistsError(
                    f"Custom module '{meta.sport}/{meta.module_id}' already exists on disk. Pass overwrite=True to update it."
                )
            target_dir = self.module_dir(meta.sport, meta.module_id)
            target_dir.mkdir(parents=True, exist_ok=True)
            self._atomic_write(target_dir / "module.py", code)
            self._atomic_write(target_dir / "meta.json", json.dumps(meta.to_dict(), indent=2, ensure_ascii=False) + "\n")
            if fixture_html is not None:
                self._atomic_write(target_dir / "fixture.html", fixture_html)
            return target_dir

    def delete(self, sport: str, module_id: str) -> None:
        target_dir = self.module_dir(sport, module_id)
        if not target_dir.exists():
            raise FileNotFoundError(f"Custom module '{sport}/{module_id}' not found")
        shutil.rmtree(target_dir)
        sport_dir = target_dir.parent
        if sport_dir.exists() and not any(sport_dir.iterdir()):
            sport_dir.rmdir()

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_name, path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
