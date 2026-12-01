"""适配器插件注册表。

新增工具若无需特殊换算，直接使用 passthrough；
只有需要把工具响应转换成统一业务对象时，才在这里注册新适配器。
"""
import json
from dataclasses import dataclass
from typing import Callable

from .replay import JsonObject, ToolVersion


def format_cny(amount_fen: int) -> str:
    yuan, cents = divmod(amount_fen, 100)
    return f"¥{yuan:,}.{cents:02d}" if cents else f"¥{yuan:,}"


def passthrough_transform(payload: JsonObject, version: ToolVersion) -> JsonObject:
    return dict(payload)


def passthrough_render(data: JsonObject) -> str:
    return f"工具返回 {json.dumps(data, ensure_ascii=False)}"


def legacy_yuan_transform(payload: JsonObject, version: ToolVersion) -> JsonObject:
    # 旧消费端写死假设：任何版本返回的都是「元」。
    return {"amount_fen": int(payload["amount"]) * 100}


def declared_unit_transform(payload: JsonObject, version: ToolVersion) -> JsonObject:
    unit = version.config.get("amount_unit")
    if unit == "yuan":
        return {"amount_fen": int(payload["amount"]) * 100}
    if unit == "fen":
        return {"amount_fen": int(payload["amount"])}
    raise ValueError(f"未知金额单位：{unit!r}，拒绝猜测换算方式")


def refund_render(data: JsonObject) -> str:
    return f"当前可退 {format_cny(int(data['amount_fen']))}"


@dataclass(frozen=True)
class Adapter:
    name: str
    transform: Callable[[JsonObject, ToolVersion], JsonObject]
    render: Callable[[JsonObject], str]


REGISTRY: dict[str, Adapter] = {
    "passthrough": Adapter("passthrough", passthrough_transform, passthrough_render),
    "legacy-yuan": Adapter("legacy-yuan", legacy_yuan_transform, refund_render),
    "declared-unit": Adapter("declared-unit", declared_unit_transform, refund_render),
}


def get_adapter(name: str) -> Adapter:
    try:
        return REGISTRY[name]
    except KeyError as error:
        raise ValueError(f"未注册的适配器：{name}") from error
