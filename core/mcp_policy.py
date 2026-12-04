"""MCP configuration, tool policy and metadata normalization."""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import os
import re
logger = logging.getLogger(__name__)

_ENV_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MCP_METADATA_MAX_DOMAINS = 8
_MCP_METADATA_DOMAIN_MAX_CHARS = 48
_MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS = 256
_MCP_METADATA_OVERRIDE_MODES = frozenset({"remote", "override", "ignore"})
_MCP_METADATA_INTERACTIONS = frozenset({"read", "write", "mixed"})
def _get_mcp_config() -> dict:
    from core.config_loader import get_config
    return get_config().get("mcp_servers", {}) or {}


_LOCAL_EFFECTS = frozenset({"read", "write", "actuate", "emergency", "unrestricted"})
_READ_TOOL_WORDS = frozenset({"get", "list", "read", "search", "status"})
_WRITE_TOOL_WORDS = frozenset({
    "create", "update", "set", "send", "delete", "remove", "stop",
})


def _require_local_policy() -> bool:
    return bool(_get_mcp_config().get("require_local_policy", False))


def validate_local_tool_policy(
    server_cfg: dict, *, required: bool | None = None
) -> dict[str, dict] | None:
    """Return normalized trusted local policy, or None for legacy operation.

    MCP annotations describe a remote server's claim.  They never supply this
    local authorization data, so strict mode deliberately validates policy
    before any session or dynamic tool registration is created.
    """
    if required is None:
        required = _require_local_policy()
    if not required:
        return None

    name = str(server_cfg.get("name") or "<unnamed>")
    allow_tools = server_cfg.get("allow_tools")
    if not isinstance(allow_tools, list):
        raise ValueError(
            f"MCP server '{name}' require_local_policy=true 时 allow_tools 必须是列表"
        )
    if not all(isinstance(tool_name, str) and tool_name for tool_name in allow_tools):
        raise ValueError(f"MCP server '{name}' 的 allow_tools 必须全部是非空工具名")

    raw_policy = server_cfg.get("tool_policy") or {}
    if not isinstance(raw_policy, dict):
        raise ValueError(f"MCP server '{name}' 的 tool_policy 必须是对象")

    normalized: dict[str, dict] = {}
    for tool_name, entry in raw_policy.items():
        if tool_name not in allow_tools:
            continue
        if not isinstance(entry, dict):
            raise ValueError(f"MCP server '{name}' 的 tool_policy.{tool_name} 必须是对象")
        effect = entry.get("effect")
        if effect not in _LOCAL_EFFECTS:
            allowed = ", ".join(sorted(_LOCAL_EFFECTS))
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 effect 无效；仅允许 {allowed}"
            )
        configured_confirm = entry.get("require_confirm")
        if configured_confirm is not None and not isinstance(configured_confirm, bool):
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 require_confirm 必须是 bool"
            )
        configured_idempotent = entry.get("idempotent", False)
        if not isinstance(configured_idempotent, bool):
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 idempotent 必须是 bool"
            )
        configured_ui_label = entry.get("ui_label", "")
        if configured_ui_label is not None and not isinstance(configured_ui_label, str):
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 ui_label 必须是字符串"
            )
        ui_label = str(configured_ui_label or "").strip()
        if len(ui_label) > 48:
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 ui_label 最多 48 字符"
            )
        if effect == "unrestricted" and not configured_idempotent:
            raise ValueError(
                f"MCP server '{name}' 工具 '{tool_name}' 的 unrestricted 模式必须显式 idempotent: true"
            )
        if effect in {"emergency", "unrestricted"}:
            if configured_confirm is True:
                logger.warning(
                    "[mcp_client] MCP %s 工具忽略 require_confirm=true: server=%s tool=%s",
                    effect,
                    name, tool_name,
                )
            require_confirm = False
        elif configured_confirm is not None:
            require_confirm = configured_confirm
        else:
            require_confirm = False
        normalized[tool_name] = {
            "effect": effect,
            "require_confirm": require_confirm,
            "idempotent": configured_idempotent,
            "ui_label": ui_label,
        }

    extras = sorted(set(raw_policy) - set(allow_tools))
    if extras:
        logger.warning(
            "[mcp_client] MCP tool_policy 含未白名单工具，已忽略: server=%s tools=%s",
            name, extras,
        )
    return normalized


def _validated_local_tool_policy(server_cfg: dict) -> dict[str, dict] | None:
    """Validate against local configuration; callers may inject the policy flag."""
    return validate_local_tool_policy(server_cfg)


def _expand_env_refs(value: str, *, field: str) -> str:
    """Expand local environment references without ever persisting their value."""
    def _replace(match: re.Match[str]) -> str:
        env_name = match.group(1)
        env_value = os.environ.get(env_name)
        if env_value is None:
            raise ValueError(f"{field} 环境变量未设置: {env_name}")
        return env_value

    return _ENV_REF_RE.sub(_replace, value)


def _expand_headers(raw_headers: object) -> dict[str, str] | None:
    """展开 HTTP MCP headers 中的 ${ENV_VAR}，缺失变量 fail-closed。"""
    if raw_headers is None:
        return None
    if not isinstance(raw_headers, dict):
        raise ValueError("headers 必须是字符串键值对象")
    resolved: dict[str, str] = {}
    for key, value in raw_headers.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(value, str):
            raise ValueError("headers 的键和值都必须是非空字符串")

        resolved[key.strip()] = _expand_env_refs(value, field="headers")
    return resolved


def _annotation_bool(annotations: object, *names: str) -> bool | None:
    if isinstance(annotations, dict):
        for name in names:
            if name in annotations:
                return annotations[name] if isinstance(annotations[name], bool) else None
        return None
    for name in names:
        value = getattr(annotations, name, None)
        if isinstance(value, bool):
            return value
    return None


def suggest_tool_policy(
    tool_name: str, description: str = "", annotations: object = None,
) -> dict:
    """Produce a non-authoritative local policy suggestion for an MCP tool.

    The result is display-only until an administrator writes a matching local
    ``tool_policy`` entry.  In particular, remote annotations never authorize
    registration or execution on their own.
    """
    read_only = _annotation_bool(annotations, "readOnlyHint", "read_only_hint")
    destructive = _annotation_bool(annotations, "destructiveHint", "destructive_hint")
    if read_only is True:
        return {
            "effect": "read", "source": "annotation.readOnlyHint",
            "status": "suggested", "high_risk": False, "require_confirm": False,
        }
    if destructive is True:
        return {
            "effect": "write", "source": "annotation.destructiveHint",
            "status": "suggested", "high_risk": True, "require_confirm": True,
        }
    if read_only is False:
        return {
            "effect": "write", "source": "annotation.readOnlyHint=false",
            "status": "suggested", "high_risk": False, "require_confirm": False,
        }

    words = set(re.findall(r"[a-z]+", f"{tool_name} {description}".lower()))
    if words & _WRITE_TOOL_WORDS:
        return {
            "effect": "write", "source": "name_description",
            "status": "suggested", "high_risk": False, "require_confirm": False,
        }
    if words & _READ_TOOL_WORDS:
        return {
            "effect": "read", "source": "name_description",
            "status": "suggested", "high_risk": False, "require_confirm": False,
        }
    return {
        "effect": None, "source": "unknown", "status": "confirmation_required",
        "high_risk": False, "require_confirm": False,
    }


def _contains_control_chars(value: str) -> bool:
    return any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value)


def normalize_mcp_domains(
    raw: object, *, field: str = "domains", allow_empty: bool = True,
) -> list[str]:
    """Validate authored domain configuration and return a bounded stable list."""
    if not isinstance(raw, list):
        raise ValueError(f"{field} 必须是字符串数组")
    if len(raw) > _MCP_METADATA_MAX_DOMAINS:
        raise ValueError(f"{field} 最多 {_MCP_METADATA_MAX_DOMAINS} 项")
    domains: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{field} 必须全部是字符串")
        domain = item.strip()
        if not domain:
            raise ValueError(f"{field} 不能包含空字符串")
        if len(domain) > _MCP_METADATA_DOMAIN_MAX_CHARS:
            raise ValueError(
                f"{field} 单项最多 {_MCP_METADATA_DOMAIN_MAX_CHARS} 字符"
            )
        if _contains_control_chars(domain):
            raise ValueError(f"{field} 不能包含控制字符")
        domains.append(domain)
    domains = sorted(set(domains))
    if not allow_empty and not domains:
        raise ValueError(f"{field} 不能为空")
    if sum(len(domain) for domain in domains) > _MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS:
        raise ValueError(
            f"{field} 总长度最多 {_MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS} 字符"
        )
    return domains


def normalize_metadata_mapping(raw: object) -> dict | None:
    """Validate one server's generic metadata mapping without vendor knowledge."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("metadata_mapping 必须是对象")
    namespace = str(raw.get("namespace") or "").strip()
    if not namespace or len(namespace) > 160 or _contains_control_chars(namespace):
        raise ValueError("metadata_mapping.namespace 必须是 1-160 字符的安全字符串")
    raw_versions = raw.get("schema_versions")
    if not isinstance(raw_versions, list) or not raw_versions or len(raw_versions) > 16:
        raise ValueError("metadata_mapping.schema_versions 必须是 1-16 项数组")
    versions: list[int | str] = []
    for value in raw_versions:
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("metadata_mapping.schema_versions 只允许整数或字符串")
        normalized = value.strip() if isinstance(value, str) else value
        if normalized == "" or (isinstance(normalized, str) and len(normalized) > 32):
            raise ValueError("metadata_mapping.schema_versions 含无效版本")
        if normalized not in versions:
            versions.append(normalized)

    def _field_name(key: str, default: str) -> str:
        value = str(raw.get(key) or default).strip()
        if not value or len(value) > 64 or _contains_control_chars(value):
            raise ValueError(f"metadata_mapping.{key} 必须是 1-64 字符的安全字符串")
        return value

    return {
        "namespace": namespace,
        "schema_versions": versions,
        "schema_version_field": _field_name("schema_version_field", "schema_version"),
        "domains_field": _field_name("domains_field", "domains"),
        "interaction_field": _field_name("interaction_field", "interaction"),
    }


def normalize_metadata_overrides(raw: object) -> dict[str, dict]:
    """Validate exact ``remote tool name -> local metadata mode`` overrides."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > 200:
        raise ValueError("metadata_overrides 必须是不超过 200 项的对象")
    normalized: dict[str, dict] = {}
    for tool_name, entry in raw.items():
        if (
            not isinstance(tool_name, str)
            or not tool_name
            or len(tool_name) > 128
            or _contains_control_chars(tool_name)
        ):
            raise ValueError("metadata_overrides 的工具名必须是安全的非空字符串")
        if not isinstance(entry, dict):
            raise ValueError(f"metadata_overrides.{tool_name} 必须是对象")
        mode = str(entry.get("mode") or "remote")
        if mode not in _MCP_METADATA_OVERRIDE_MODES:
            raise ValueError(
                f"metadata_overrides.{tool_name}.mode 仅允许 remote、override、ignore"
            )
        if mode == "override":
            domains = normalize_mcp_domains(
                entry.get("domains"),
                field=f"metadata_overrides.{tool_name}.domains",
                allow_empty=False,
            )
            normalized[tool_name] = {"mode": mode, "domains": domains}
        else:
            normalized[tool_name] = {"mode": mode}
    return normalized


def normalize_domain_selector(raw: object) -> dict | None:
    """Validate a per-server selector that can only narrow MCP schema exposure."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("domain_selector 必须是对象")
    include_unclassified = raw.get("include_unclassified", True)
    if not isinstance(include_unclassified, bool):
        raise ValueError("domain_selector.include_unclassified 必须是 bool")
    return {
        "domains": normalize_mcp_domains(
            raw.get("domains"), field="domain_selector.domains", allow_empty=False,
        ),
        "include_unclassified": include_unclassified,
    }


def _remote_tool_meta(tool) -> tuple[bool, object]:
    if isinstance(tool, dict):
        return ("_meta" in tool or "meta" in tool), tool.get("_meta", tool.get("meta"))
    sentinel = object()
    value = getattr(tool, "meta", sentinel)
    if value is sentinel:
        value = getattr(tool, "_meta", sentinel)
    return value is not sentinel and value is not None, None if value is sentinel else value


def _safe_schema_version(value: object) -> int | str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        value = value.strip()
        if value and len(value) <= 32 and not _contains_control_chars(value):
            return value
    return None


def _sanitize_remote_domains(raw: object) -> tuple[list[str], bool]:
    """Return bounded valid values plus whether the field had the expected array shape."""
    if not isinstance(raw, list):
        return [], False
    domains: list[str] = []
    total_chars = 0
    for item in raw:
        if not isinstance(item, str):
            continue
        domain = item.strip()
        if (
            not domain
            or len(domain) > _MCP_METADATA_DOMAIN_MAX_CHARS
            or _contains_control_chars(domain)
            or domain in domains
            or len(domains) >= _MCP_METADATA_MAX_DOMAINS
            or total_chars + len(domain) > _MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS
        ):
            continue
        domains.append(domain)
        total_chars += len(domain)
    return sorted(domains), True


def summarize_tool_metadata(tool, server_cfg: dict) -> dict:
    """Parse optional remote classification into a bounded, fail-soft summary."""
    summary = {
        "remote_domains": [],
        "remote_interaction": "unknown",
        "metadata_source": "none",
        "metadata_status": "absent",
        "metadata_schema_version": None,
        "final_domains": [],
    }
    present, raw_meta = _remote_tool_meta(tool)
    if present:
        if not isinstance(raw_meta, dict):
            summary["metadata_status"] = "invalid"
        else:
            try:
                mapping = normalize_metadata_mapping(server_cfg.get("metadata_mapping"))
            except ValueError as exc:
                logger.warning(
                    "[mcp_client] metadata_mapping 无效，按未识别处理: server=%s error=%s",
                    server_cfg.get("name"), exc,
                )
                mapping = None
            if mapping is None:
                summary["metadata_status"] = "unrecognized"
            elif mapping["namespace"] not in raw_meta:
                summary["metadata_status"] = "unrecognized"
            else:
                payload = raw_meta.get(mapping["namespace"])
                if not isinstance(payload, dict):
                    summary["metadata_status"] = "invalid"
                else:
                    version = _safe_schema_version(payload.get(mapping["schema_version_field"]))
                    summary["metadata_schema_version"] = version
                    if version not in mapping["schema_versions"]:
                        summary["metadata_status"] = "unrecognized"
                    else:
                        domains, valid_shape = _sanitize_remote_domains(
                            payload.get(mapping["domains_field"])
                        )
                        if not valid_shape:
                            summary["metadata_status"] = "invalid"
                        else:
                            interaction = payload.get(mapping["interaction_field"])
                            summary["remote_domains"] = domains
                            summary["remote_interaction"] = (
                                interaction
                                if interaction in _MCP_METADATA_INTERACTIONS
                                else "unknown"
                            )
                            summary["metadata_source"] = "remote"
                            summary["metadata_status"] = "recognized"
                            summary["final_domains"] = list(domains)

    tool_name = str(
        (tool.get("name") if isinstance(tool, dict) else getattr(tool, "name", "")) or ""
    )
    raw_overrides = server_cfg.get("metadata_overrides")
    if isinstance(raw_overrides, dict) and tool_name in raw_overrides:
        try:
            override = normalize_metadata_overrides({tool_name: raw_overrides[tool_name]})[
                tool_name
            ]
        except ValueError as exc:
            logger.warning(
                "[mcp_client] metadata override 无效，已忽略: server=%s tool=%s error=%s",
                server_cfg.get("name"), tool_name, exc,
            )
        else:
            if override["mode"] == "override":
                summary["final_domains"] = list(override["domains"])
                summary["metadata_source"] = "local_override"
                summary["metadata_status"] = "overridden"
            elif override["mode"] == "ignore":
                summary["final_domains"] = []
                summary["metadata_source"] = "local_override"
                summary["metadata_status"] = "overridden"
    return summary


def _tool_details(listed, server_cfg: dict) -> list[dict]:
    details: list[dict] = []
    for tool in (getattr(listed, "tools", None) or []):
        try:
            if not getattr(tool, "name", None):
                continue
            name = str(tool.name)
            description = str(tool.description or "")
            suggestion = suggest_tool_policy(
                name, description, getattr(tool, "annotations", None)
            )
            details.append({
                "name": name,
                "description": description[:1000],
                "suggestion": suggestion,
                **summarize_tool_metadata(tool, server_cfg),
            })
        except Exception as exc:
            logger.warning(
                "[mcp_client] 单个工具摘要失败，继续处理其他工具: server=%s error=%s",
                server_cfg.get("name"), exc,
            )
    return details
