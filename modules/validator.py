import ast
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from modules.base import ModuleKind, ModuleMeta, validate_slug

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    meta: ModuleMeta | None = None
    sample_output: Any = None
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "meta": self.meta.to_dict() if self.meta else None,
            "sample_output": self.sample_output,
            "duration_ms": self.duration_ms,
        }


class ModuleValidator:
    """Static AST gate + isolated subprocess verification for agent-authored sport modules."""

    ALLOWED_ROOT_IMPORTS: frozenset[str] = frozenset(
        {
            "bs4",
            "collections",
            "dataclasses",
            "datetime",
            "enum",
            "functools",
            "itertools",
            "json",
            "math",
            "models",
            "re",
            "statistics",
            "typing",
        }
    )
    ALLOWED_EXACT_IMPORTS: frozenset[str] = frozenset(
        {
            "modules.base",
            "urllib.parse",
        }
    )
    FORBIDDEN_CALLS: frozenset[str] = frozenset(
        {
            "__import__",
            "breakpoint",
            "compile",
            "delattr",
            "eval",
            "exec",
            "getattr",
            "globals",
            "input",
            "locals",
            "open",
            "setattr",
            "vars",
        }
    )
    FORBIDDEN_NAMES: frozenset[str] = frozenset(
        {
            "__builtins__",
            "__import__",
            "__loader__",
            "__spec__",
        }
    )
    ALLOWED_DUNDER_ATTRS: frozenset[str] = frozenset(
        {
            "__dataclass_fields__",
            "__dict__",
            "__init__",
            "__name__",
        }
    )

    @classmethod
    def _is_import_allowed(cls, module_name: str) -> bool:
        if module_name in cls.ALLOWED_EXACT_IMPORTS:
            return True
        root = module_name.split(".", 1)[0]
        if root in cls.ALLOWED_ROOT_IMPORTS:
            return True
        return any(module_name.startswith(f"{allowed}.") for allowed in cls.ALLOWED_EXACT_IMPORTS)

    @classmethod
    def validate_ast(cls, code: str) -> list[str]:
        if not code or not code.strip():
            return ["Module code cannot be empty"]

        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return [f"SyntaxError at line {exc.lineno}: {exc.msg}"]

        errors: list[str] = []
        has_class = False

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                has_class = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if not cls._is_import_allowed(alias.name):
                        errors.append(f"Disallowed import: '{alias.name}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0 or not node.module:
                    errors.append("Relative imports are not allowed in custom sport modules")
                elif not cls._is_import_allowed(node.module):
                    errors.append(f"Disallowed import from: '{node.module}'")
            elif isinstance(node, ast.Call):
                func_name = cls._extract_call_name(node.func)
                if func_name in cls.FORBIDDEN_CALLS:
                    errors.append(f"Disallowed call: '{func_name}()'")
            elif isinstance(node, ast.Name):
                if node.id in cls.FORBIDDEN_NAMES:
                    errors.append(f"Disallowed identifier: '{node.id}'")
            elif isinstance(node, ast.Attribute):
                attr = node.attr
                if attr.startswith("__") and attr.endswith("__") and attr not in cls.ALLOWED_DUNDER_ATTRS:
                    errors.append(f"Disallowed dunder attribute access: '.{attr}'")

        if not has_class:
            errors.append("Module code must define a BaseSportModule subclass")

        return errors

    @staticmethod
    def _extract_call_name(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    def dry_run(
        self,
        code: str,
        *,
        sport: str,
        module_id: str,
        kind: ModuleKind | str,
        html: str | None = None,
        url: str | None = None,
        params: dict[str, Any] | None = None,
        timeout_s: float = 5.0,
    ) -> ValidationResult:
        try:
            clean_sport = validate_slug(sport, "sport")
            clean_module_id = validate_slug(module_id, "module_id")
            clean_kind = kind if isinstance(kind, ModuleKind) else ModuleKind(kind)
        except ValueError as exc:
            return ValidationResult(ok=False, errors=[str(exc)])

        ast_errors = self.validate_ast(code)
        if ast_errors:
            return ValidationResult(ok=False, errors=ast_errors)

        payload = {
            "code": code,
            "sport": clean_sport,
            "module_id": clean_module_id,
            "kind": clean_kind.value,
            "html": html,
            "url": url or "https://www.flashscore.com/",
            "params": params or {},
        }

        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(REPO_ROOT),
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "modules._runner"],
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                cwd=str(REPO_ROOT),
                env=env,
            )
        except subprocess.TimeoutExpired:
            return ValidationResult(
                ok=False,
                errors=[f"Module dry-run timed out after {timeout_s:.1f}s"],
            )

        if completed.returncode != 0:
            stderr = completed.stderr.strip() or f"Subprocess exited with code {completed.returncode}"
            return ValidationResult(ok=False, errors=[f"Validation runner failed: {stderr}"])

        try:
            data = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            return ValidationResult(ok=False, errors=[f"Invalid runner output: {exc}"])

        meta = ModuleMeta.from_dict(data["meta"]) if data.get("meta") else None
        return ValidationResult(
            ok=bool(data.get("ok")),
            errors=list(data.get("errors") or []),
            warnings=list(data.get("warnings") or []),
            meta=meta,
            sample_output=data.get("sample_output"),
            duration_ms=data.get("duration_ms"),
        )
