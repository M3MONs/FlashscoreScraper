from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Literal

from bs4 import BeautifulSoup

SLUG_PATTERN = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,48}\Z")


def safe_int(value: Any, default: int = 1) -> int:
    """Converts value to int safely, returning default for None, bool, or invalid values."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_slug_variants(text: str) -> tuple[str, ...]:
    """Returns candidate slug forms for matching UI labels/aliases against module_ids."""
    lowered = text.strip().lower()
    if not lowered:
        return ()
    hyphenated = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    underscored = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")
    variants: list[str] = []
    for candidate in (lowered, hyphenated, underscored):
        if candidate and candidate not in variants:
            variants.append(candidate)
    return tuple(variants)


def validate_slug(value: str, label: str = "identifier") -> str:
    if not isinstance(value, str) or not SLUG_PATTERN.match(value):
        raise ValueError(
            f"Invalid {label} '{value}': must match {SLUG_PATTERN.pattern} "
            "(lowercase letters, digits, '-' or '_', no path separators)"
        )
    return value


class ModuleKind(str, Enum):
    CUSTOM = "custom"
    EVENT = "event"
    STATS = "stats"
    LEAGUE = "league"
    EVENT_INFO = "event_info"
    ODDS = "odds"


class TargetType(str, Enum):
    EVENT = "event"
    LEAGUE = "league"
    URL = "url"


@dataclass(frozen=True)
class ParseContext:
    sport: str
    url: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModuleMeta:
    sport: str
    module_id: str
    kind: ModuleKind
    target: TargetType
    description: str
    source: Literal["builtin", "custom"]
    url_path: str = ""
    wait_for_selector: str | None = None
    load_more_selector: str | None = None
    sections: tuple[str, ...] = ()
    sample_url: str | None = None
    version: int = 1
    status: Literal["active", "error"] = "active"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sport": self.sport,
            "module_id": self.module_id,
            "kind": self.kind.value,
            "target": self.target.value,
            "description": self.description,
            "source": self.source,
            "url_path": self.url_path,
            "wait_for_selector": self.wait_for_selector,
            "load_more_selector": self.load_more_selector,
            "sections": list(self.sections),
            "sample_url": self.sample_url,
            "version": self.version,
            "status": self.status,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModuleMeta":
        return cls(
            sport=str(data["sport"]),
            module_id=str(data["module_id"]),
            kind=ModuleKind(data["kind"]),
            target=TargetType(data.get("target", TargetType.EVENT.value)),
            description=str(data.get("description", "")),
            source="custom" if data.get("source") == "custom" else "builtin",
            url_path=str(data.get("url_path", "")),
            wait_for_selector=data.get("wait_for_selector"),
            load_more_selector=data.get("load_more_selector"),
            sections=tuple(data.get("sections") or ()),
            sample_url=data.get("sample_url"),
            version=safe_int(data.get("version"), 1),
            status="error" if data.get("status") == "error" else "active",
            error=data.get("error"),
        )


class BaseSportModule(ABC):
    """Unified contract for both built-in and agent-authored sport modules."""

    sport: str
    module_id: str
    kind: ModuleKind = ModuleKind.CUSTOM
    target: TargetType = TargetType.EVENT
    description: str = ""
    url_path: str = ""
    wait_for_selector: str | None = None
    load_more_selector: str | None = None
    sections: tuple[str, ...] = ()

    @abstractmethod
    def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
        """Extracts structured JSON-serializable data from the parsed HTML page."""

    @classmethod
    def build_meta(
        cls,
        *,
        source: Literal["builtin", "custom"],
        description: str | None = None,
        sample_url: str | None = None,
        version: int = 1,
    ) -> ModuleMeta:
        kind = cls.kind if isinstance(cls.kind, ModuleKind) else ModuleKind(cls.kind)
        target = cls.target if isinstance(cls.target, TargetType) else TargetType(cls.target)
        return ModuleMeta(
            sport=validate_slug(cls.sport, "sport"),
            module_id=validate_slug(cls.module_id, "module_id"),
            kind=kind,
            target=target,
            description=description if description is not None else cls.description,
            source=source,
            url_path=cls.url_path,
            wait_for_selector=cls.wait_for_selector,
            load_more_selector=cls.load_more_selector,
            sections=tuple(cls.sections),
            sample_url=sample_url,
            version=version,
            status="active",
            error=None,
        )
