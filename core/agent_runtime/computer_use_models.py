"""In-memory protocol projections for Computer Use sessions."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import Callable
from core.agent_runtime.models import TaskLease, TaskPrincipal
MAX_STEPS = 32

@dataclass
class Device:
    identity: str
    device_id: str
    session_id: str
    principal: TaskPrincipal
    scope: str
    expires: float
    heartbeat: float
    state: str = "ready"
    focus_ready: bool = False
    cloud_vision: bool | None = None
    cloud_route: dict = field(default_factory=dict, repr=False)
    agent_task_id: str = ""
    visual_verify: bool = False
    switch_authorization: bool = False

@dataclass
class Delivery:
    seq: int
    nonce: str
    step: dict
    expires: float
    receipt: asyncio.Future
    dispatched: bool = False
    frame_size: tuple[int, int] | None = None
    vision_revoked: bool = False
    vision_claims: set[int] = field(default_factory=set)
    vision_error: str | None = None
    cloud_dispatched: bool = False
    vision_timeout_ms: int = 0
    visual_evidence: dict | None = None

@dataclass
class Run:
    device: Device
    lease: TaskLease
    deadline: float
    delivery: Delivery | None = None
    steps: int = 0
    actions: int = 0
    total_ms: int = 0
    worker: asyncio.Task | None = None
    last_vision: dict | None = None
    step_limit: int = MAX_STEPS
    reserve_plan: Callable[[], bool] | None = None
    parent_allowed: Callable[[], bool] | None = None
    completed: asyncio.Future | None = None
    checkpoint_requested: bool = False
    evidence: dict | None = None
    worker_habits: str = ""
    prior_actions: list[dict] = field(default_factory=list)
    acknowledged_actions: list[dict] = field(default_factory=list)
    observe_only: bool = False
    visual_assertion: str = ""
    revision: int = 0
    last_input: dict | None = None
    verification_attempted: bool = False
