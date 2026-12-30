"""Isolated subprocess runner used by ModuleValidator.dry_run."""

import inspect
import json
import sys
import time
import traceback
from typing import Any

from bs4 import BeautifulSoup

from modules.base import BaseSportModule, ModuleKind, ParseContext
from utils.json_formatter import JsonFormatter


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


def _run_payload(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload["code"]
    expected_sport = payload["sport"]
    expected_module_id = payload["module_id"]
    expected_kind = ModuleKind(payload["kind"])
    html = payload.get("html")
    url = payload.get("url") or "https://www.flashscore.com/"
    params = payload.get("params") or {}

    errors: list[str] = []
    warnings: list[str] = []
    start = time.perf_counter()

    namespace: dict[str, Any] = {"__name__": f"_dry_run_{expected_sport}_{expected_module_id}"}
    try:
        exec(compile(code, f"{expected_sport}/{expected_module_id}/module.py", "exec"), namespace)
        cls = _find_module_class(namespace)
        meta = cls.build_meta(source="custom")
    except Exception as exc:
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
    if meta.kind != expected_kind:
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
    except Exception as exc:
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


def main() -> None:
    raw = sys.stdin.read()
    payload = json.loads(raw)
    result = _run_payload(payload)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
