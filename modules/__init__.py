from pathlib import Path
import threading

from modules.base import (
    BaseSportModule,
    ModuleKind,
    ModuleMeta,
    ParseContext,
    TargetType,
    normalize_slug_variants,
    safe_int,
    validate_slug,
)
from modules.registry import ModuleRegistry
from modules.store import ModuleStore, resolve_modules_dir
from modules.subprocess_module import SubprocessSportModule
from modules.validator import ModuleValidator, ValidationResult

_registry_lock = threading.Lock()
_registries: dict[Path, ModuleRegistry] = {}


def get_registry(modules_dir: Path | str | None = None) -> ModuleRegistry:
    """Returns the cached ModuleRegistry for the resolved modules directory.

    Passing an explicit ``modules_dir`` never mutates the default registry used when
    ``modules_dir=None`` (which always resolves from ``FLASHSCORE_MODULES_DIR`` or ``./sport_modules``).
    """
    resolved = resolve_modules_dir(modules_dir)
    with _registry_lock:
        registry = _registries.get(resolved)
        if registry is None:
            registry = ModuleRegistry(store=ModuleStore(resolved))
            _registries[resolved] = registry
        return registry


def reset_registry() -> None:
    """Clears all cached registries (primarily for tests)."""
    with _registry_lock:
        _registries.clear()


__all__ = [
    "BaseSportModule",
    "ModuleKind",
    "ModuleMeta",
    "ModuleRegistry",
    "ModuleStore",
    "ModuleValidator",
    "ParseContext",
    "SubprocessSportModule",
    "TargetType",
    "ValidationResult",
    "get_registry",
    "normalize_slug_variants",
    "reset_registry",
    "resolve_modules_dir",
    "safe_int",
    "validate_slug",
]
