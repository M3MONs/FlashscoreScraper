"""Isolated subprocess runner for both validation dry-runs and live custom module execution."""

import builtins
import inspect
import io
import json
from pathlib import Path
import sys
import time
import traceback
import types
from typing import Any

from bs4 import BeautifulSoup

from modules.base import BaseSportModule, ModuleKind, ParseContext
from modules.validator import ModuleValidator
from utils.json_formatter import JsonFormatter

_REAL_IMPORT = builtins.__import__


class _SafeModuleProxy:
    """Read-only proxy over an allowlisted module that hides non-allowlisted submodule leaks."""

    def __init__(self, module: types.ModuleType) -> None:
        object.__setattr__(self, "_mod", module)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__") and name not in ModuleValidator.ALLOWED_DUNDER_ATTRS:
            raise AttributeError(f"Access to '{name}' is not allowed")
        if name in ModuleValidator.FORBIDDEN_ATTRS:
            raise AttributeError(f"Access to '{name}' is not allowed")
        mod = object.__getattribute__(self, "_mod")
        value = getattr(mod, name)
        if isinstance(value, types.ModuleType):
            if not ModuleValidator._is_import_allowed(value.__name__):
                raise AttributeError(f"Access to disallowed module '{value.__name__}' is blocked")
            return _SafeModuleProxy(value)
        return value

    def __dir__(self) -> list[str]:
        mod = object.__getattribute__(self, "_mod")
        return [
            key
            for key, value in vars(mod).items()
            if key not in ModuleValidator.FORBIDDEN_ATTRS
            and not (isinstance(value, types.ModuleType) and not ModuleValidator._is_import_allowed(value.__name__))
        ]


def _safe_import(
    name: str,
    globals_dict: dict[str, Any] | None = None,
    locals_dict: dict[str, Any] | None = None,
    fromlist: tuple[str, ...] | list[str] = (),
    level: int = 0,
) -> Any:
    if level != 0:
        raise ImportError("Relative imports are not allowed in custom sport modules")
    if not ModuleValidator._is_import_allowed(name):
        raise ImportError(f"Disallowed import: '{name}'")
    if fromlist:
        for sym in fromlist:
            if sym == "*" or sym in ModuleValidator.FORBIDDEN_ATTRS or sym in ModuleValidator.FORBIDDEN_NAMES:
                raise ImportError(f"Disallowed import symbol: 'from {name} import {sym}'")
    mod = _REAL_IMPORT(name, globals_dict, locals_dict, fromlist, 0)
    if isinstance(mod, types.ModuleType):
        return _SafeModuleProxy(mod)
    return mod


def _safe_type(obj: Any) -> Any:
    return type(obj)


def _safe_hasattr(obj: Any, name: str) -> bool:
    if not isinstance(name, str) or name in ModuleValidator.FORBIDDEN_ATTRS:
        return False
    if name.startswith("__") and name.endswith("__") and name not in ModuleValidator.ALLOWED_DUNDER_ATTRS:
        return False
    return hasattr(obj, name)


def _build_safe_builtins() -> dict[str, Any]:
    allowed_names = (
        "__build_class__",
        "abs",
        "all",
        "any",
        "ascii",
        "bin",
        "bool",
        "bytearray",
        "bytes",
        "callable",
        "chr",
        "classmethod",
        "complex",
        "dict",
        "divmod",
        "enumerate",
        "filter",
        "float",
        "format",
        "frozenset",
        "hash",
        "hex",
        "id",
        "int",
        "isinstance",
        "issubclass",
        "iter",
        "len",
        "list",
        "map",
        "max",
        "min",
        "next",
        "object",
        "oct",
        "ord",
        "pow",
        "print",
        "property",
        "range",
        "repr",
        "reversed",
        "round",
        "set",
        "slice",
        "sorted",
        "staticmethod",
        "str",
        "sum",
        "super",
        "tuple",
        "zip",
        "ArithmeticError",
        "AssertionError",
        "AttributeError",
        "Exception",
        "IndexError",
        "KeyError",
        "LookupError",
        "NotImplementedError",
        "RuntimeError",
        "StopIteration",
        "TypeError",
        "ValueError",
        "ZeroDivisionError",
        "True",
        "False",
        "None",
        "NotImplemented",
        "Ellipsis",
    )
    safe = {name: getattr(builtins, name) for name in allowed_names if hasattr(builtins, name)}
    safe["__import__"] = _safe_import
    safe["type"] = _safe_type
    safe["hasattr"] = _safe_hasattr
    return safe


def _find_module_class(namespace: dict[str, Any]) -> type[BaseSportModule]:
    candidates = [
        obj
        for obj in namespace.values()
        if inspect.isclass(obj)
        and issubclass(obj, BaseSportModule)
        and obj is not BaseSportModule
        and not inspect.isabstract(obj)
    ]
    if not candidates:
        raise ValueError("Module code must define a concrete subclass of BaseSportModule")
    if len(candidates) > 1:
        names = ", ".join(c.__name__ for c in candidates)
        raise ValueError(f"Module code must define exactly one BaseSportModule subclass, found: {names}")
    return candidates[0]


def _exec_sandboxed(code: str, sport: str, module_id: str) -> type[BaseSportModule]:
    ast_errors = ModuleValidator.validate_ast(code)
    if ast_errors:
        raise ValueError("; ".join(ast_errors))

    namespace: dict[str, Any] = {
        "__name__": f"_sandbox_{sport}_{module_id}",
        "__builtins__": _build_safe_builtins(),
    }
    exec(compile(code, f"{sport}/{module_id}/module.py", "exec"), namespace)
    return _find_module_class(namespace)


def _run_dry_run(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload["code"]
    expected_sport = payload["sport"]
    expected_module_id = payload["module_id"]
    raw_kind = payload.get("kind")
    expected_kind = ModuleKind(raw_kind) if raw_kind is not None else None
    html = payload.get("html")
    url = payload.get("url") or "https://www.flashscore.com/"
    params = payload.get("params") or {}

    errors: list[str] = []
    warnings: list[str] = []
    start = time.perf_counter()

    try:
        cls = _exec_sandboxed(code, expected_sport, expected_module_id)
        meta = cls.build_meta(source="custom")
    except BaseException as exc:
        return {
            "ok": False,
            "errors": [f"{type(exc).__name__}: {exc}", traceback.format_exc(limit=5)],
            "warnings": warnings,
            "meta": None,
            "sample_output": None,
            "duration_ms": int((time.perf_counter() - start) * 1000),
        }

    if meta.sport != expected_sport:
        errors.append(f"Class attribute sport='{meta.sport}' does not match expected '{expected_sport}'")
    if meta.module_id != expected_module_id:
        errors.append(f"Class attribute module_id='{meta.module_id}' does not match expected '{expected_module_id}'")
    if expected_kind is not None and meta.kind != expected_kind:
        errors.append(f"Class attribute kind='{meta.kind.value}' does not match expected '{expected_kind.value}'")

    if errors:
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "meta": meta.to_dict(),
            "sample_output": None,
            "duration_ms": int((time.perf_counter() - start) * 1000),
        }

    sample_output: Any = None
    try:
        instance = cls()
        if html is not None:
            soup = BeautifulSoup(html, "html.parser")
            raw_output = instance.parse(soup, ParseContext(sport=expected_sport, url=url, params=params))
            serializable = JsonFormatter._convert_to_serializable(raw_output)
            json.dumps(serializable, ensure_ascii=False)
            sample_output = serializable
            if sample_output in (None, {}, []):
                warnings.append("parse() returned an empty result on the provided HTML snapshot")
    except BaseException as exc:
        errors.append(f"Runtime error in parse(): {type(exc).__name__}: {exc}")
        errors.append(traceback.format_exc(limit=6))

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "meta": meta.to_dict(),
        "sample_output": sample_output,
        "duration_ms": int((time.perf_counter() - start) * 1000),
    }


def _run_parse(payload: dict[str, Any]) -> dict[str, Any]:
    sport = payload["sport"]
    module_id = payload["module_id"]
    module_path = payload.get("module_path")
    code = payload.get("code")
    if code is None:
        if not module_path:
            return {"ok": False, "errors": ["Missing module_path or code"], "data": None}
        code = Path(module_path).read_text(encoding="utf-8")

    html = payload.get("html") or ""
    url = payload.get("url") or ""
    params = payload.get("params") or {}

    try:
        cls = _exec_sandboxed(code, sport, module_id)
        instance = cls()
        soup = BeautifulSoup(html, "html.parser")
        raw_output = instance.parse(soup, ParseContext(sport=sport, url=url, params=params))
        serializable = JsonFormatter._convert_to_serializable(raw_output)
        json.dumps(serializable, ensure_ascii=False)
        return {"ok": True, "errors": [], "data": serializable}
    except BaseException as exc:
        return {
            "ok": False,
            "errors": [f"{type(exc).__name__}: {exc}", traceback.format_exc(limit=6)],
            "data": None,
        }


def main() -> None:
    protocol_out = sys.stdout
    raw = sys.stdin.read()
    payload = json.loads(raw)

    # Redirect stdout while executing untrusted module code so print() cannot corrupt the JSON wire protocol.
    sys.stdout = io.StringIO()
    try:
        mode = payload.get("mode", "dry_run")
        if mode == "parse":
            result = _run_parse(payload)
        else:
            result = _run_dry_run(payload)
    finally:
        sys.stdout = protocol_out

    protocol_out.write(json.dumps(result, ensure_ascii=False))
    protocol_out.flush()


if __name__ == "__main__":
    main()
