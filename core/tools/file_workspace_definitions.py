"""File and workspace tool definitions and invocation adapter."""

import hashlib
import json


def _file_path_loop_context(context):
    from core.tools.file_path_hints import prompt_hint

    hint = prompt_hint(
        context.get("last_user_text"), uid=context.get("uid"),
        is_group=context.get("is_group", False),
        is_proactive=context.get("is_proactive", False),
    )
    if hint:
        hint["_loop_placement"] = "after_nudge"
    return hint


async def _fs_list_wrapper(
    path: str | None = None,
    depth: int = 1,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    from core.tools.fs_browse import fs_list
    return fs_list(path=path, depth=depth, user_id=user_id, char_id=char_id)


async def _fs_read_wrapper(
    path: str,
    offset: int = 0,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    from core.tools.fs_browse import fs_read
    return fs_read(path=path, offset=offset, user_id=user_id, char_id=char_id)


async def _workspace_list_wrapper(path: str | None = None, depth: int = 1, *, user_id: str | None = None, char_id: str | None = None) -> str:
    from core.agent_runtime.workspace import list_workspace
    from core.agent_runtime.models import TaskPrincipal
    return json.dumps(list_workspace(TaskPrincipal.reality(user_id or "", char_id or ""), path, depth), ensure_ascii=False)


async def _workspace_read_wrapper(path: str, *, user_id: str | None = None, char_id: str | None = None) -> str:
    from core.agent_runtime.workspace import read_workspace
    from core.agent_runtime.models import TaskPrincipal
    return read_workspace(TaskPrincipal.reality(user_id or "", char_id or ""), path)


def _workspace_tool_request(idem: str):
    """Workspace execute() has no canonical turn_id; bind the request fingerprint."""
    from core.agent_runtime.models import CausationRef
    return CausationRef("tool_request", idem)


async def _workspace_write_wrapper(path: str, content: str, *, operation: str, confirmed: bool = False, user_id: str | None = None, char_id: str | None = None) -> str:
    from core.agent_runtime.workspace import write_workspace
    from core.agent_runtime.models import TaskPrincipal, RetryPolicy
    from core.agent_runtime.task_manager import create_task, claim_next, complete_task, fail_task
    principal = TaskPrincipal.reality(user_id or "", char_id or "")
    capability = f"workspace.{operation}"
    idem = hashlib.sha256((operation + "\0" + path + "\0" + content).encode("utf-8")).hexdigest()
    receipt, created = create_task(
        principal,
        capability=capability,
        source="tool",
        idempotency_key=idem,
        ttl_seconds=300,
        retry_policy=RetryPolicy.NEVER.value,
        causation_ref=_workspace_tool_request(idem),
        request_fingerprint=idem,
    )
    if not created and receipt["status"] in {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    lease = claim_next(principal, task_id=receipt["task_id"], capabilities={capability})
    if lease is None:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    try:
        result = write_workspace(principal, path, content, overwrite=operation == "update", operation=operation)
        if lease:
            complete_task(principal, lease, result_metadata={"outcome_code": "written", "counters": {"bytes": result["size"], "version": result["version"]}})
        return json.dumps({"receipt": receipt["task_id"], **result}, ensure_ascii=False)
    except Exception as exc:
        if lease:
            fail_task(principal, lease, error_code=getattr(exc, "code", "workspace_write_failed"))
        raise


async def _workspace_create_wrapper(path: str, content: str, *, user_id: str | None = None, char_id: str | None = None) -> str:
    return await _workspace_write_wrapper(path, content, operation="create", user_id=user_id, char_id=char_id)


async def _workspace_update_wrapper(path: str, content: str, *, confirmed: bool = False, user_id: str | None = None, char_id: str | None = None) -> str:
    return await _workspace_write_wrapper(path, content, operation="update", confirmed=confirmed, user_id=user_id, char_id=char_id)


async def _workspace_delete_wrapper(path: str, *, confirmed: bool = False, user_id: str | None = None, char_id: str | None = None) -> str:
    from core.agent_runtime.workspace import delete_workspace
    from core.agent_runtime.models import TaskPrincipal, RetryPolicy
    from core.agent_runtime.task_manager import create_task, claim_next, complete_task, fail_task
    principal = TaskPrincipal.reality(user_id or "", char_id or "")
    idem = hashlib.sha256(("delete\0" + path).encode("utf-8")).hexdigest()
    receipt, created = create_task(
        principal,
        capability="workspace.delete",
        source="tool",
        idempotency_key=idem,
        ttl_seconds=300,
        retry_policy=RetryPolicy.NEVER.value,
        causation_ref=_workspace_tool_request(idem),
        request_fingerprint=idem,
    )
    if not created and receipt["status"] in {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    lease = claim_next(principal, task_id=receipt["task_id"], capabilities={"workspace.delete"})
    if lease is None:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    try:
        result = delete_workspace(principal, path, confirmed=True)
        if lease:
            complete_task(principal, lease, result_metadata={"outcome_code": "deleted", "counters": {"version": result["version"]}})
        return json.dumps({"receipt": receipt["task_id"], **result}, ensure_ascii=False)
    except Exception as exc:
        if lease:
            fail_task(principal, lease, error_code=getattr(exc, "code", "workspace_delete_failed"))
        raise


async def _workspace_undo_wrapper(path: str, *, confirmed: bool = False, user_id: str | None = None, char_id: str | None = None) -> str:
    from core.agent_runtime.workspace import undo_workspace
    from core.agent_runtime.models import TaskPrincipal, RetryPolicy
    from core.agent_runtime.task_manager import create_task, claim_next, complete_task, fail_task
    principal = TaskPrincipal.reality(user_id or "", char_id or "")
    idem = hashlib.sha256(("undo\0" + path).encode("utf-8")).hexdigest()
    receipt, created = create_task(
        principal,
        capability="workspace.update",
        source="tool",
        idempotency_key=idem,
        ttl_seconds=300,
        retry_policy=RetryPolicy.NEVER.value,
        causation_ref=_workspace_tool_request(idem),
        request_fingerprint=idem,
    )
    if not created and receipt["status"] in {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    lease = claim_next(principal, task_id=receipt["task_id"], capabilities={"workspace.update"})
    if lease is None:
        return json.dumps({"receipt": receipt["task_id"], "status": receipt["status"], "duplicate": True}, ensure_ascii=False)
    try:
        result = undo_workspace(principal, path, confirmed=True)
        if lease:
            complete_task(principal, lease, result_metadata={"outcome_code": "undone", "counters": {"version": result["version"]}})
        return json.dumps({"receipt": receipt["task_id"], **result}, ensure_ascii=False)
    except Exception as exc:
        if lease:
            fail_task(principal, lease, error_code=getattr(exc, "code", "workspace_undo_failed"))
        raise


async def _process_run_wrapper(
    program: str,
    args: list[str] | None = None,
    interpreter: str = "python",
    wall_seconds: int = 60,
    output_bytes: int = 262144,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    """Run one explicitly requested, workspace-scoped temporary program."""
    from core.agent_runtime.models import TaskPrincipal
    from core.agent_runtime.process_runner import ProcessLimits, run_process_task

    principal = TaskPrincipal.reality(user_id or "", char_id or "")
    result = await run_process_task(
        principal,
        program=program,
        args=args,
        interpreter=interpreter,
        idempotency_key=hashlib.sha256(
            json.dumps([program, args or [], interpreter, wall_seconds, output_bytes], separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        limits=ProcessLimits(wall_seconds=wall_seconds, output_bytes=output_bytes),
    )
    return json.dumps({
        "receipt": result.get("receipt"),
        "stdout": result.get("stdout", ""),
        "stderr": result.get("stderr", ""),
        "returncode": result.get("returncode"),
        "truncated": bool(result.get("truncated")),
        "duplicate": bool(result.get("duplicate", False)),
    }, ensure_ascii=False)


async def _invoke_fs_list(call):
    func = call.func
    tool_name = call.tool_name
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    origin = call.origin
    for key in ("user_id", "uid", "char_id", "owner", "realm"):
        if key in tool_args:
            result = "grant_principal_mismatch"
            break
    else:
        if tool_name in {"start_agent_task", "get_agent_task", "cancel_agent_task"}:
            result = await func(user_id=user_id, char_id=char_id, origin=origin, **tool_args)
        else:
            result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result



def register_file_tools(registry):
        registry["fs_list"] = {
            "func": _fs_list_wrapper,
            "description": (
                "列出后端仓库/内部目录或本机普通目录的文件和子目录；此工具只读。"
                "省略 path 时返回发现提示（含常用 allow_roots）。需要读取文件正文时使用 fs_read。"
                "远程部署只能列本进程后端资料，不能列用户电脑。"
            ),
            "dangerous": False,
            "category": "fs",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "要浏览的目录路径；相对路径按常用 allow_roots 解析。省略时返回发现提示。",
                    },
                    "depth": {
                        "type": "integer",
                        "enum": [1, 2],
                        "description": "列举的目录深度，只能为 1 或 2；省略时为 1。",
                    },
                },
                "required": [],
            },
            "examples": ["看看这个目录里有什么", "列一下这个文件夹"],
            "keywords": ["列目录", "看看目录", "文件夹里有什么"],
            "trace_args": ["path"],
        }

        registry["fs_read"] = {
            "func": _fs_read_wrapper,
            "description": (
                "读取后端代码/配置/日志或本机普通文本文件；此工具只读。"
                "敏感值会先脱敏再截断。私钥和凭据库会被拒绝。远程部署只能读本进程后端资料。"
            ),
            "dangerous": False,
            "category": "fs",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "要读取的文件路径；相对路径按常用 allow_roots 解析，绝对路径可以是本机普通文件。",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "脱敏后的字符偏移，用于分页；省略时从开头读取。",
                    },
                },
                "required": ["path"],
            },
            "examples": ["读一下这个文件", "打开看看这个文档写了什么"],
            "keywords": ["读文件", "打开这个文件", "看看这个文档"],
            "trace_args": ["path"],
        }
        registry["fs_read"]["loop_context_provider"] = _file_path_loop_context

        registry["workspace_list"] = {
            "func": _workspace_list_wrapper,
            "description": "列出已授权 workspace 的目录内容，只返回受限元数据。",
            "dangerous": False, "category": "fs",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "可选的已授权工作区目录；相对路径使用第一个配置根目录。"},
                "depth": {"type": "integer", "enum": [1, 2], "description": "目录遍历深度，只允许 1 或 2。"},
            }, "required": []},
            "examples": ["列出工作区文件"], "keywords": ["工作区", "列目录"], "trace_args": ["path"],
        }

        registry["workspace_read"] = {
            "func": _workspace_read_wrapper,
            "description": "读取已授权 workspace 中的文本文件。",
            "dangerous": False, "category": "fs",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "已授权工作区内的 UTF-8 文本文件路径。"},
            }, "required": ["path"]},
            "examples": ["读取工作区文档"], "keywords": ["工作区", "读文件"], "trace_args": ["path"],
        }

        registry["workspace_create"] = {
            "func": _workspace_create_wrapper,
            "description": "在已授权 workspace 创建新的文本文件；文件已存在时拒绝。",
            "dangerous": False, "category": "fs", "effect": "write",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "已授权工作区内尚不存在的文本文件路径。"},
                "content": {"type": "string", "description": "要写入的新文件 UTF-8 文本正文。"},
            }, "required": ["path", "content"]},
            "examples": ["在工作区新建文档"], "keywords": ["工作区", "新建文件"], "trace_args": ["path"],
        }

        registry["workspace_update"] = {
            "func": _workspace_update_wrapper,
            "description": "更新已授权 workspace 中的文本文件。",
            "dangerous": True, "category": "fs", "effect": "write",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "已授权工作区内已存在的文本文件路径。"},
                "content": {"type": "string", "description": "用于替换文件的 UTF-8 文本正文。"},
            }, "required": ["path", "content"]},
            "examples": ["更新工作区文档"], "keywords": ["工作区", "更新文件", "覆盖文件"], "trace_args": ["path"],
        }

        registry["workspace_delete"] = {
            "func": _workspace_delete_wrapper,
            "description": "删除已授权 workspace 中的文件。",
            "dangerous": True, "category": "fs", "effect": "write",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "已授权工作区内要删除的受支持文本文件路径。"},
            }, "required": ["path"]},
            "examples": ["删除工作区文件"], "keywords": ["工作区", "删除文件"], "trace_args": ["path"],
        }

        registry["workspace_undo"] = {
            "func": _workspace_undo_wrapper,
            "description": "撤销 workspace 文件最近一次受控变更。",
            "dangerous": True, "category": "fs", "effect": "write",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "已授权工作区内要恢复最近版本的文本文件路径。"},
            }, "required": ["path"]},
            "examples": ["撤销工作区文件修改"], "keywords": ["工作区", "撤销修改"], "trace_args": ["path"],
        }

        registry["process_run"] = {
            "func": _process_run_wrapper,
            "description": "在已授权 workspace 内运行一个短时 allowlist 程序；不接受 shell 字符串，网络关闭，输出和资源受限。仅在用户明确要求执行该工作区程序时调用。",
            "dangerous": True, "category": "system", "effect": "write",
            "parameters": {"type": "object", "properties": {
                "program": {"type": "string", "description": "workspace 内的相对程序路径，默认只允许 .py。"},
                "args": {"type": "array", "items": {"type": "string", "maxLength": 2048}, "maxItems": 64, "description": "结构化程序参数，不是 shell 命令字符串。"},
                "interpreter": {"type": "string", "enum": ["python", "python3"], "description": "已配置的解释器 allowlist 名称。"},
                "wall_seconds": {"type": "integer", "minimum": 1, "maximum": 900, "description": "进程允许运行的最长秒数，超时会以未知结果结束。"},
                "output_bytes": {"type": "integer", "minimum": 1, "maximum": 1048576, "description": "stdout 与 stderr 合计的最大字节数，超出部分会截断。"},
            }, "required": ["program"]},
            "examples": ["运行工作区里的整理脚本"],
            "keywords": ["运行脚本", "执行程序", "整理工作区"],
            "trace_args": ["program", "interpreter"],
        }
