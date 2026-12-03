"""Compatibility surface for durable Reality task lifecycle operations."""
from __future__ import annotations
from core.agent_runtime import task_persistence, task_store
from core.agent_runtime.task_lifecycle_common import *
from core.agent_runtime.task_lifecycle_common import _now, _validate_principal, _validate_name, _validate_code, _digest, _normalize_causation, _request_digest, _normalize_result_metadata, _receipt, _clear_lease, _terminalize, _NAME_RE, _CODE_RE, _TASK_ID_RE, _DIGEST_RE, _CAUSATION_KINDS, _RESULT_KEYS
from core.agent_runtime.task_lifecycle_admission import create_task, _find, enqueue_task, claim_next
from core.agent_runtime.task_lifecycle_execution import (_require_lease, renew_lease, complete_task, checkpoint_task, fail_task, acknowledge_cancel, acknowledge_pause, unknown_task)
from core.agent_runtime.task_lifecycle_control import (reconcile_outcome_unknown, request_cancel, request_pause, resume_task, confirm_task, mark_waiting_confirmation, read_agent_checkpoint)
from core.agent_runtime.task_lifecycle_queries import (get_task, list_tasks, recover_scope, recover_all_tasks, observability_snapshot)
from core.agent_runtime.models import CausationRef, RetryPolicy, TaskLease, TaskPrincipal, TaskRecord, TaskStatus
from core.agent_runtime.task_manager import TaskManagerError
# Legacy internal persistence hooks were historically visible via the façade.
_load_records = task_persistence.load_records
_save_records = task_persistence.save_records
_recover_records = task_persistence._recover_records
