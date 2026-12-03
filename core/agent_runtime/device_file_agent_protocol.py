"""Protocol and in-memory state projections for device file sessions."""
from __future__ import annotations
import asyncio
import secrets
from dataclasses import dataclass, field
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated
from core.agent_runtime.models import TaskPrincipal

VERSION = "device-file-agent.v1"

CAPABILITY = "device_file_agent"

EPOCH = secrets.token_hex(16)

MAX_BYTES = 65536

TASK_SECONDS = 600

ACTION_SECONDS = 30

MAX_ACTIONS = 30

MAX_FILES = 20

MAX_REPAIRS = 3

MAX_PLAN_CALLS = MAX_ACTIONS + 2 * MAX_REPAIRS + 4

Id = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]

Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

WRITES = {"create", "patch", "undo"}

ATOMIC_READS = {"list_dir", "stat", "find_name", "search_text", "read_page"}

READ_INTENTS = {"inspect", "search", "read"}

INTENTS = READ_INTENTS | {"edit", "create"}




class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)



class Grant(Strict):
    workspace_id: Id
    revision: Id
    alias: str = Field(min_length=1, max_length=100)
    write: bool



class Poll(Strict):
    protocol: Literal["device-file-agent.v1"]
    device_id: Id
    device_epoch: Id
    state: Literal["enabled", "paused", "disabled"]
    grants: list[Grant] = Field(max_length=16)
    operations: list[str] = Field(default_factory=list, max_length=16)



class Ref(Strict):
    server_epoch: Id
    device_id: Id
    device_epoch: Id
    task_id: Id
    workspace_id: Id
    revision: Id
    nonce: Id
    lease: Hash
    seq: int = Field(ge=1, le=MAX_ACTIONS)



class Action(Strict):
    op: Literal["find", "read", "patch", "create", "undo", "verify",
                "list_dir", "stat", "find_name", "search_text", "read_page", "browser"]
    path: str = Field(default="", max_length=512)
    query: str = Field(default="", max_length=4096)
    start: int = Field(default=1, ge=1, le=262144)
    expected_sha256: Hash | None = None
    before: str = Field(default="", max_length=8192)
    after: str = Field(default="", max_length=8192)
    version_id: Id | None = None



class Result(Strict):
    ref: Ref
    code: Literal[
        "ok", "path_denied", "unsupported_text", "read_only", "revision_conflict",
        "patch_context_mismatch", "already_exists", "io_failed", "outcome_unknown",
        "grant_changed", "invalid_action", "not_found", "expired", "storage_full",
        "unsupported_operation", "protocol_mismatch", "stale_cursor", "invalid_cursor",
    ]
    body: dict = Field(default_factory=dict)



@dataclass
class Device:
    identity: str
    device_id: str
    epoch: str
    actor: TaskPrincipal
    expires: float
    grants: dict[str, Grant]
    operations: frozenset[str] = frozenset()


@dataclass
class Delivery:
    ref: Ref
    action: Action
    future: asyncio.Future
    expires: float
    sent: bool = False


@dataclass
class Run:
    actor: TaskPrincipal
    device: Device
    grant: Grant
    task_id: str
    expires: float
    delivery: Delivery | None = None
    receipt: dict = field(default_factory=dict)
    paused: bool = False
    instructions: list[str] = field(default_factory=list)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    evidence: dict = field(default_factory=dict)
    interactive: bool = False
    commands: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=1))
