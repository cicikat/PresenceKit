"""Pydantic request/response schemas for the MCP admin routes."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

class McpMetadataMapping(BaseModel):
    namespace: str = Field(min_length=1, max_length=160)
    schema_versions: list[int | str] = Field(min_length=1, max_length=16)
    schema_version_field: str = Field(default="schema_version", min_length=1, max_length=64)
    domains_field: str = Field(default="domains", min_length=1, max_length=64)
    interaction_field: str = Field(default="interaction", min_length=1, max_length=64)

class McpMetadataOverride(BaseModel):
    mode: Literal["remote", "override", "ignore"] = "remote"
    domains: list[str] = Field(default_factory=list)

class McpDomainSelector(BaseModel):
    domains: list[str] = Field(min_length=1)
    include_unclassified: bool = True

class McpServerDraft(BaseModel):
    name: str
    url: str
    transport: Literal["sse", "streamable-http", "http"] = "streamable-http"
    use_proxy: bool = False
    headers: dict[str, str] = Field(default_factory=dict)
    allow_tools: list[str] = Field(default_factory=list)
    tool_policy: Optional[dict[str, "McpToolPolicy"]] = None
    enabled: bool = True
    tool_timeout_s: float = 30
    tool_timeouts_s: dict[str, float] = Field(default_factory=dict)
    metadata_mapping: Optional[McpMetadataMapping] = None
    domain_selector: Optional[McpDomainSelector] = None

class McpSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None

class McpToolPolicy(BaseModel):
    effect: Literal["read", "write", "actuate", "emergency", "unrestricted"]
    require_confirm: Optional[bool] = None
    idempotent: Optional[bool] = None
    ui_label: Optional[str] = Field(default=None, min_length=1, max_length=48)

class McpServerUpdate(BaseModel):
    enabled: Optional[bool] = None
    allow_tools: Optional[list[str]] = None
    tool_policy: Optional[dict[str, McpToolPolicy]] = None
    bulk_authorize: Optional[Literal["default", "unrestricted"]] = None
    headers: Optional[dict[str, str]] = None
    tool_timeout_s: Optional[float] = None
    tool_timeouts_s: Optional[dict[str, float]] = None
    use_proxy: Optional[bool] = None
    tool_presets: Optional[list[dict]] = None
    active_tool_preset: Optional[str] = None
    metadata_mapping: Optional[McpMetadataMapping] = None
    metadata_overrides: Optional[dict[str, McpMetadataOverride]] = None
    domain_selector: Optional[McpDomainSelector] = None

class McpConsoleInvoke(BaseModel):
    server: str = Field(min_length=1, max_length=64)
    tool: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
