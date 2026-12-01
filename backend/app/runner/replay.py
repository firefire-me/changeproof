import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
JsonObject = dict[str, Any]
AssertionType = Literal["schema", "jsonpath_eq", "jsonpath_ne", "jsonpath_gt", "jsonpath_gte", "jsonpath_contains", "exists"]


class _Missing:
    """路径取值失败的哨兵；深拷贝时保持单例身份。"""

    def __repr__(self) -> str:
        return "<MISSING>"

    def __copy__(self) -> "_Missing":
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> "_Missing":
        return self


MISSING = _Missing()


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def fingerprint(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


_PATH_TOKEN = re.compile(r"^([A-Za-z_][\w]*)(?:\[(\d+)\])?$")


def resolve_path(payload: object, path: str) -> object:
    """解析最小 JSONPath：$.a.b、$.a[0].b，找不到返回 MISSING。"""
    if not path.startswith("$."):
        raise ValueError(f"路径必须以 $. 开头：{path}")
    current = payload
    for token in path[2:].split("."):
        match = _PATH_TOKEN.match(token)
        if not match:
            raise ValueError(f"不支持的路径片段：{token}")
        name, index = match.groups()
        if not isinstance(current, dict) or name not in current:
            return MISSING
        current = current[name]
        if index is not None:
            if not isinstance(current, list):
                return MISSING
            position = int(index)
            if position >= len(current):
                return MISSING
            current = current[position]
    return current


@dataclass(frozen=True)
class AssertionSpec:
    step: str
    type: AssertionType
    code: str
    path: str | None = None
    expected: Any = MISSING
    message: str | None = None

    def __post_init__(self) -> None:
        if self.type != "schema" and not self.path:
            raise ValueError(f"断言 {self.code} 缺少 path")
        if self.type.startswith("jsonpath_") and self.expected is MISSING:
            raise ValueError(f"断言 {self.code} 缺少 expected")


@dataclass(frozen=True)
class CoverageSpec:
    step: str
    path: str
    code: str
    message: str


@dataclass(frozen=True)
class Case:
    case_id: str
    tool_name: str
    title: str
    summary: str
    question: str
    arguments: JsonObject
    assertions: list[AssertionSpec]
    coverage: list[CoverageSpec] = field(default_factory=list)


@dataclass(frozen=True)
class ToolVersion:
    version: str
    config: JsonObject
    response_schema: JsonObject

    def response_error(self, payload: JsonObject) -> str | None:
        error = next(Draft202012Validator(self.response_schema).iter_errors(payload), None)
        return error.message if error is not None else None


@dataclass(frozen=True)
class ProbeSpec:
    kind: str
    adapter: str
    when_assertion_code: str


@dataclass(frozen=True)
class ToolSpec:
    tool_name: str
    title: str
    consumer_adapter: str
    default_baseline: str
    default_candidate: str
    versions: dict[str, ToolVersion]
    probe: ProbeSpec | None


@dataclass(frozen=True)
class Replay:
    case_id: str
    tool_version: str
    tool_name: str
    arguments: JsonObject
    occurrence: int
    response: JsonObject

    @property
    def key(self) -> tuple[str, str, str, str, int]:
        return self.case_id, self.tool_version, self.tool_name, canonical_json(self.arguments), self.occurrence

    @property
    def sha256(self) -> str:
        return fingerprint(asdict(self))


class ReplayIndex:
    def __init__(self, entries: list[Replay]) -> None:
        self._entries = {entry.key: entry for entry in entries}
        if len(self._entries) != len(entries):
            raise ValueError("Duplicate replay key")

    def find(
        self, case_id: str, version: str, name: str, arguments: JsonObject, occurrence: int
    ) -> Replay | None:
        return self._entries.get((case_id, version, name, canonical_json(arguments), occurrence))


@dataclass(frozen=True)
class Suite:
    cases: dict[str, Case]
    tools: dict[str, ToolSpec]
    replays: ReplayIndex


def _read(directory: Path, name: str) -> Any:
    return json.loads((directory / name).read_text(encoding="utf-8"))


def load_suite(directory: Path = FIXTURES) -> Suite:
    cases = [
        Case(
            assertions=[AssertionSpec(**item) for item in raw["assertions"]],
            coverage=[CoverageSpec(**item) for item in raw.get("coverage", [])],
            **{key: value for key, value in raw.items() if key not in ("assertions", "coverage")},
        )
        for raw in _read(directory, "cases.json")
    ]

    tools: list[ToolSpec] = []
    for raw_tool in _read(directory, "tools.json")["tools"]:
        versions: dict[str, ToolVersion] = {}
        for raw_version in raw_tool["versions"]:
            schema = raw_version["response_schema"]
            Draft202012Validator.check_schema(schema)
            version = ToolVersion(
                version=raw_version["version"], config=raw_version.get("config", {}), response_schema=schema
            )
            versions[version.version] = version
        probe = ProbeSpec(**raw_tool["probe"]) if raw_tool.get("probe") else None
        tools.append(ToolSpec(
            tool_name=raw_tool["tool_name"],
            title=raw_tool["title"],
            consumer_adapter=raw_tool["consumer_adapter"],
            default_baseline=raw_tool["default_baseline"],
            default_candidate=raw_tool["default_candidate"],
            versions=versions,
            probe=probe,
        ))

    entries = [Replay(**item) for item in _read(directory, "replays.json")]
    suite = Suite(
        cases={case.case_id: case for case in cases},
        tools={tool.tool_name: tool for tool in tools},
        replays=ReplayIndex(entries),
    )
    for case in suite.cases.values():
        if case.tool_name not in suite.tools:
            raise ValueError(f"案例 {case.case_id} 引用了未注册工具 {case.tool_name}")
    return suite
