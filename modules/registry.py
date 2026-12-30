import logging
from pathlib import Path
import threading
from typing import Any

from models.sports import Sports
from modules.base import BaseSportModule, ModuleKind, ModuleMeta, TargetType, safe_int, validate_slug
from modules.builtin_adapters import build_builtin_modules
from modules.store import ModuleStore
from modules.subprocess_module import SubprocessSportModule
from modules.validator import ModuleValidator, ValidationResult

logger = logging.getLogger(__name__)


class ModuleRegistry:
    """Single source of truth for built-in and agent-authored sport modules."""

    def __init__(
        self,
        store: ModuleStore | None = None,
        validator: ModuleValidator | None = None,
    ) -> None:
        self.store = store or ModuleStore()
        self.validator = validator or ModuleValidator()
        self._lock = threading.RLock()
        self._builtins: dict[tuple[str, str], tuple[ModuleMeta, type[BaseSportModule]]] = build_builtin_modules()
        self._custom: dict[tuple[str, str], tuple[ModuleMeta, Path | None]] = {}
        self.reload_custom_modules()

    def list_sports(self) -> list[str]:
        with self._lock:
            sports = {s.value for s in Sports}
            sports.update(sport for sport, _ in self._builtins)
            sports.update(sport for (sport, _), (meta, _) in self._custom.items() if meta.status == "active")
            return sorted(sports)

    def list_modules(
        self,
        sport: str | None = None,
        kind: ModuleKind | str | None = None,
        *,
        include_errors: bool = True,
    ) -> list[ModuleMeta]:
        clean_kind = kind if isinstance(kind, ModuleKind) or kind is None else ModuleKind(kind)
        with self._lock:
            items: list[ModuleMeta] = []
            for meta, _ in self._builtins.values():
                if self._matches(meta, sport, clean_kind, include_errors=True):
                    items.append(meta)
            for meta, _ in self._custom.values():
                if self._matches(meta, sport, clean_kind, include_errors=include_errors):
                    items.append(meta)
            return sorted(items, key=lambda m: (m.sport, m.kind.value, m.module_id))

    @staticmethod
    def _matches(
        meta: ModuleMeta,
        sport: str | None,
        kind: ModuleKind | None,
        *,
        include_errors: bool,
    ) -> bool:
        if sport is not None and meta.sport != sport:
            return False
        if kind is not None and meta.kind != kind:
            return False
        if not include_errors and meta.status != "active":
            return False
        return True

    def get_meta(self, sport: str, module_id: str) -> ModuleMeta:
        key = (validate_slug(sport, "sport"), validate_slug(module_id, "module_id"))
        with self._lock:
            if key in self._builtins:
                return self._builtins[key][0]
            if key in self._custom:
                return self._custom[key][0]
        raise KeyError(f"Module '{sport}/{module_id}' not found")

    def get(self, sport: str, module_id: str) -> BaseSportModule:
        key = (validate_slug(sport, "sport"), validate_slug(module_id, "module_id"))
        with self._lock:
            if key in self._builtins:
                _, cls = self._builtins[key]
                return cls()
            if key in self._custom:
                meta, module_path = self._custom[key]
                if module_path is None or meta.status != "active":
                    raise RuntimeError(f"Custom module '{sport}/{module_id}' is quarantined: {meta.error}")
                return SubprocessSportModule(meta, module_path)
        raise KeyError(f"Module '{sport}/{module_id}' not found")

    def get_by_kind(self, sport: str, kind: ModuleKind | str) -> BaseSportModule | None:
        clean_kind = kind if isinstance(kind, ModuleKind) else ModuleKind(kind)
        with self._lock:
            for (s, _), (meta, cls) in self._builtins.items():
                if s == sport and meta.kind == clean_kind:
                    return cls()
            for (s, _), (meta, module_path) in self._custom.items():
                if s == sport and meta.kind == clean_kind and meta.status == "active" and module_path is not None:
                    return SubprocessSportModule(meta, module_path)
        return None

    def get_custom_by_kind(self, sport: str, kind: ModuleKind | str) -> list[BaseSportModule]:
        clean_kind = kind if isinstance(kind, ModuleKind) else ModuleKind(kind)
        with self._lock:
            results: list[BaseSportModule] = []
            for (s, _), (meta, module_path) in self._custom.items():
                if s == sport and meta.kind == clean_kind and meta.status == "active" and module_path is not None:
                    results.append(SubprocessSportModule(meta, module_path))
            return results

    def read_source(self, sport: str, module_id: str) -> tuple[ModuleMeta, str]:
        key = (validate_slug(sport, "sport"), validate_slug(module_id, "module_id"))
        with self._lock:
            if key in self._builtins:
                raise ValueError(f"Module '{sport}/{module_id}' is a built-in module; source inspection is only for custom modules")
            if key not in self._custom:
                raise KeyError(f"Custom module '{sport}/{module_id}' not found")
            meta = self._custom[key][0]
        return meta, self.store.read_code(sport, module_id)

    def _read_disk_version(self, sport: str, module_id: str) -> int:
        try:
            raw = self.store.read_meta(sport, module_id)
            if isinstance(raw, dict):
                return safe_int(raw.get("version"), 0)
        except Exception:
            pass
        return 0

    def save_custom(
        self,
        *,
        sport: str,
        module_id: str,
        kind: ModuleKind | str,
        code: str,
        description: str,
        html: str | None = None,
        url: str | None = None,
        sample_url: str | None = None,
        overwrite: bool = False,
    ) -> tuple[ModuleMeta, ValidationResult]:
        clean_sport = validate_slug(sport, "sport")
        clean_module_id = validate_slug(module_id, "module_id")
        clean_kind = kind if isinstance(kind, ModuleKind) else ModuleKind(kind)
        key = (clean_sport, clean_module_id)

        with self._lock:
            if key in self._builtins:
                raise ValueError(
                    f"Cannot overwrite built-in module '{clean_sport}/{clean_module_id}'. "
                    "Choose a new module_id or target a sport without a built-in module."
                )
            existing = self._custom.get(key)
            if not overwrite and (existing is not None or self.store.exists(clean_sport, clean_module_id)):
                raise FileExistsError(
                    f"Custom module '{clean_sport}/{clean_module_id}' already exists. Pass overwrite=True to update it."
                )
            preview_version = (existing[0].version + 1) if existing is not None else 1

        validation = self.validator.dry_run(
            code,
            sport=clean_sport,
            module_id=clean_module_id,
            kind=clean_kind,
            html=html,
            url=url or sample_url,
        )
        if not validation.ok or validation.meta is None:
            return (
                ModuleMeta(
                    sport=clean_sport,
                    module_id=clean_module_id,
                    kind=clean_kind,
                    target=TargetType.EVENT,
                    description=description,
                    source="custom",
                    sample_url=sample_url,
                    version=preview_version,
                    status="error",
                    error="; ".join(validation.errors),
                ),
                validation,
            )

        with self._lock, self.store.locked():
            if key in self._builtins:
                raise ValueError(
                    f"Cannot overwrite built-in module '{clean_sport}/{clean_module_id}'. "
                    "Choose a new module_id or target a sport without a built-in module."
                )
            existing = self._custom.get(key)
            exists_on_disk = self.store.exists(clean_sport, clean_module_id)
            if not overwrite and (existing is not None or exists_on_disk):
                raise FileExistsError(
                    f"Custom module '{clean_sport}/{clean_module_id}' already exists. Pass overwrite=True to update it."
                )

            current_version = max(
                existing[0].version if existing is not None else 0,
                self._read_disk_version(clean_sport, clean_module_id) if exists_on_disk else 0,
            )
            next_version = current_version + 1

            final_meta = ModuleMeta(
                sport=validation.meta.sport,
                module_id=validation.meta.module_id,
                kind=validation.meta.kind,
                target=validation.meta.target,
                description=description or validation.meta.description,
                source="custom",
                url_path=validation.meta.url_path,
                wait_for_selector=validation.meta.wait_for_selector,
                load_more_selector=validation.meta.load_more_selector,
                sections=validation.meta.sections,
                sample_url=sample_url or url,
                version=next_version,
                status="active",
                error=None,
            )
            mod_dir = self.store.write(final_meta, code, fixture_html=html, overwrite=overwrite)
            self._custom[key] = (final_meta, mod_dir / "module.py")

        return final_meta, validation

    def delete_custom(self, sport: str, module_id: str) -> None:
        key = (validate_slug(sport, "sport"), validate_slug(module_id, "module_id"))
        with self._lock, self.store.locked():
            if key in self._builtins:
                raise ValueError(f"Cannot delete built-in module '{sport}/{module_id}'")
            if key not in self._custom and not self.store.exists(sport, module_id):
                raise KeyError(f"Custom module '{sport}/{module_id}' not found")
            self.store.delete(sport, module_id)
            self._custom.pop(key, None)

    def reload_custom_modules(self) -> list[ModuleMeta]:
        with self._lock:
            loaded: dict[tuple[str, str], tuple[ModuleMeta, Path | None]] = {}
            for sport, module_id, mod_dir in self.store.list_entries():
                if (sport, module_id) in self._builtins:
                    logger.warning("Skipping custom module '%s/%s': shadowed by built-in module", sport, module_id)
                    continue
                meta_obj, module_path = self._load_entry_safely(sport, module_id, mod_dir)
                loaded[(sport, module_id)] = (meta_obj, module_path)
            self._custom = loaded
            return [meta for meta, _ in self._custom.values()]

    def _load_entry_safely(
        self,
        sport: str,
        module_id: str,
        mod_dir: Path,
    ) -> tuple[ModuleMeta, Path | None]:
        raw_meta: dict[str, Any] = {}
        module_path = mod_dir / "module.py"
        try:
            loaded_meta = self.store.read_meta(sport, module_id)
            if isinstance(loaded_meta, dict):
                raw_meta = loaded_meta

            code = module_path.read_text(encoding="utf-8")
            ast_errors = self.validator.validate_ast(code)
            if ast_errors:
                raise ValueError("; ".join(ast_errors))

            expected_kind = ModuleKind(raw_meta["kind"]) if "kind" in raw_meta and raw_meta["kind"] is not None else None
            validation = self.validator.dry_run(
                code,
                sport=sport,
                module_id=module_id,
                kind=expected_kind,
                html=None,
            )
            if not validation.ok or validation.meta is None:
                raise ValueError("; ".join(validation.errors) or "Module validation failed")

            meta = ModuleMeta(
                sport=validation.meta.sport,
                module_id=validation.meta.module_id,
                kind=validation.meta.kind,
                target=validation.meta.target,
                description=str(raw_meta.get("description") or validation.meta.description),
                source="custom",
                url_path=validation.meta.url_path,
                wait_for_selector=validation.meta.wait_for_selector,
                load_more_selector=validation.meta.load_more_selector,
                sections=validation.meta.sections,
                sample_url=raw_meta.get("sample_url"),
                version=safe_int(raw_meta.get("version"), 1),
                status="active",
                error=None,
            )
            return meta, module_path
        except Exception as exc:
            logger.error("Quarantining broken custom module '%s/%s': %s", sport, module_id, exc)
            valid_kinds = {k.value for k in ModuleKind}
            valid_targets = {t.value for t in TargetType}
            quarantined = ModuleMeta(
                sport=sport,
                module_id=module_id,
                kind=ModuleKind(raw_meta["kind"]) if raw_meta.get("kind") in valid_kinds else ModuleKind.CUSTOM,
                target=TargetType(raw_meta["target"]) if raw_meta.get("target") in valid_targets else TargetType.EVENT,
                description=str(raw_meta.get("description") or ""),
                source="custom",
                sample_url=raw_meta.get("sample_url"),
                version=safe_int(raw_meta.get("version"), 1),
                status="error",
                error=str(exc),
            )
            return quarantined, None
