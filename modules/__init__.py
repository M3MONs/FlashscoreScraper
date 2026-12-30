from pathlib import Path

from modules.base import BaseSportModule, ModuleKind, ModuleMeta, ParseContext, TargetType, validate_slug
from modules.registry import ModuleRegistry
from modules.store import ModuleStore, resolve_modules_dir
from modules.validator import ModuleValidator, ValidationResult

_default_registry: ModuleRegistry | None = None
_default_modules_dir: Path | None = None


def get_registry(modules_dir: Path | str | None = None) -> ModuleRegistry:
    """Returns the process-wide ModuleRegistry.

    When called with ``modules_dir=None``, returns the currently active registry if one has already
    been configured (e.g. via ``--modules-dir`` or ``create_mcp_server``), otherwise initializes it
    from ``FLASHSCORE_MODULES_DIR`` or the default ``./sport_modules`` directory.
    """
    global _default_registry, _default_modules_dir
    if modules_dir is None and _default_registry is not None:
        return _default_registry
    resolved = resolve_modules_dir(modules_dir)
    if _default_registry is None or _default_modules_dir != resolved:
        _default_modules_dir = resolved
        _default_registry = ModuleRegistry(store=ModuleStore(resolved))
    return _default_registry


def reset_registry() -> None:
    """Clears the cached default registry (primarily for tests)."""
    global _default_registry, _default_modules_dir
    _default_registry = None
    _default_modules_dir = None


__all__ = [
    "BaseSportModule",
    "ModuleKind",
    "ModuleMeta",
    "ModuleRegistry",
    "ModuleStore",
    "ModuleValidator",
    "ParseContext",
    "TargetType",
    "ValidationResult",
    "get_registry",
    "reset_registry",
    "resolve_modules_dir",
    "validate_slug",
]
