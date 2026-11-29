#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

#   Contact: DLmaster_361@163.com


"""托管表单和运行期覆盖使用同一份字段规则。引擎提供字段清单与自动发现条件。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from .overrides import DroppedOverride

HSRFieldGroup = Literal[
    "common", "team", "support", "activity", "replenish", "reroll", "misc"
]
"""字段分组：``common`` 在弹窗里平铺，其余各成一个默认收起的折叠面板。
分组显示名由前端 i18n（``hsrFieldGroup.<group>``）提供。"""


@dataclass(frozen=True, slots=True)
class ManagedFieldVisibleWhen:
    """同模块同引擎里字段 ``key`` 的当前值在 ``values`` 中时才显示。"""

    key: str
    values: tuple[Any, ...]

    def asdict(self) -> dict[str, Any]:
        return {"key": self.key, "values": list(self.values)}


@dataclass(frozen=True, slots=True)
class ManagedFieldSpec:
    """字段表里的一项。

    ``label`` / ``description`` 不为 ``None`` 时覆盖从原生配置说明推出来的文案；
    ``type`` 用于原生值可能为空（YAML 里只写了键名）的列表字段。
    """

    key: str
    group: HSRFieldGroup = "common"
    visible_when: ManagedFieldVisibleWhen | None = None
    label: str | None = None
    description: str | None = None
    type: str | None = None


def _specs(
    group: HSRFieldGroup, *keys: str | ManagedFieldSpec
) -> tuple[ManagedFieldSpec, ...]:
    return tuple(
        key if isinstance(key, ManagedFieldSpec) else ManagedFieldSpec(key, group)
        for key in keys
    )


def _on(key: str) -> ManagedFieldVisibleWhen:
    """从属字段只在总开关 ``key`` 打开时显示（只影响表单，运行时照常套用）。"""

    return ManagedFieldVisibleWhen(key, (True,))


AUTO_FIELD_GROUP: HSRFieldGroup = "misc"


@dataclass(frozen=True, slots=True)
class HSRManagedFieldOption:
    value: Any
    label: str

    def asdict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class HSRManagedField:
    key: str
    label: str
    type: str
    value: Any
    description: str = ""
    options: tuple[HSRManagedFieldOption, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    readonly: bool = False
    group: HSRFieldGroup = "common"
    """分组；``common`` 平铺，其余各成一个默认收起的折叠面板"""
    overridden: bool = False
    """当前计划（``plan_owner`` 指向的那份 ``Managed.Options``）对该键有生效中的覆盖值"""
    native_value: Any = None
    """引擎原生配置里的值，重置单项后前端可直接显示"""
    visible_when: ManagedFieldVisibleWhen | None = None
    """同模块同引擎里另一字段取特定值时才显示"""

    def asdict(self) -> dict[str, Any]:
        data = asdict(self)
        data["options"] = [item.asdict() for item in self.options]
        data["visible_when"] = (
            self.visible_when.asdict() if self.visible_when is not None else None
        )
        return data


@dataclass(frozen=True, slots=True)
class HSRManagedModule:
    """一个引擎下一个模块的托管表单。

    ``warnings`` 只放人类可读的表单级提示（如三月七缺配置说明文件）；
    ``dropped_overrides`` 记录该模块被忽略的 ``Managed.Options`` 覆盖键，
    前端据此提示并提供清理入口。
    """

    key: str
    engine: str
    fields: tuple[HSRManagedField, ...]
    source: str
    warnings: tuple[str, ...] = ()
    dropped_overrides: tuple[DroppedOverride, ...] = ()

    def asdict(self) -> dict[str, Any]:
        data = asdict(self)
        data["fields"] = [item.asdict() for item in self.fields]
        data["warnings"] = list(self.warnings)
        data["dropped_overrides"] = [item.asdict() for item in self.dropped_overrides]
        return data


def _field_type(value: Any, options: tuple[HSRManagedFieldOption, ...]) -> str:
    if options:
        return "select"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, (list, dict)):
        return "json"
    return "string"


def _field(
    spec: ManagedFieldSpec,
    native_value: Any,
    value: Any,
    *,
    label: str | None = None,
    description: str = "",
    options: tuple[HSRManagedFieldOption, ...] = (),
    minimum: float | None = None,
    maximum: float | None = None,
    overridden: bool = False,
) -> HSRManagedField:
    return HSRManagedField(
        key=spec.key,
        label=spec.label or label or spec.key,
        type=spec.type or _field_type(native_value, options),
        value=value,
        description=(spec.description if spec.description is not None else description),
        options=options,
        minimum=minimum,
        maximum=maximum,
        group=spec.group,
        overridden=overridden,
        native_value=native_value,
        visible_when=spec.visible_when,
    )


def _effective_override_keys(
    overrides: dict[str, Any], dropped: tuple[DroppedOverride, ...]
) -> frozenset[str]:
    """计划里对本模块生效中的覆盖键：保存过、且没被当成失效覆盖丢弃的。"""

    dropped_keys = {item.key for item in dropped}
    return frozenset(str(key) for key in overrides if str(key) not in dropped_keys)


@dataclass(frozen=True, slots=True)
class FieldCatalog:
    """按引擎声明组织可覆盖的字段；未知标量可由前缀规则识别。"""

    modules: Mapping[str, tuple[ManagedFieldSpec, ...]]
    prefixes: Mapping[str, tuple[str, ...]]
    excluded: frozenset[str]
    excluded_suffixes: tuple[str, ...] = ()

    def discover(self, module_key: str, native: Mapping[str, Any]) -> tuple[str, ...]:
        prefixes = self.prefixes.get(module_key, ())
        listed = {spec.key for specs in self.modules.values() for spec in specs}
        return tuple(
            key
            for key, value in ((str(key), value) for key, value in native.items())
            if key.startswith(prefixes)
            and key not in listed
            and key not in self.excluded
            and not key.endswith(self.excluded_suffixes)
            and isinstance(value, (bool, int, float, str))
        )

    def specs(
        self, module_key: str, native: Mapping[str, Any] | None = None
    ) -> tuple[ManagedFieldSpec, ...]:
        specs = self.modules.get(module_key, ())
        if native is None:
            return specs
        return specs + tuple(
            ManagedFieldSpec(key, AUTO_FIELD_GROUP)
            for key in self.discover(module_key, native)
        )

    def keys(self, module_key: str, native: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(spec.key for spec in self.specs(module_key, native))
