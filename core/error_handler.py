"""
错误处理模块：统一的错误日志记录。

重试不在本模块：LLM 重试的唯一所有者是 core.llm_failover（EIR-1.0/E0-02），
本模块不提供 with_retry 之类的重试/降级包装，也不提供角色口吻失败文案。
"""

import logging
import traceback
from datetime import datetime


def _write_error_log(module_name: str, error: Exception):
    """把错误信息写入 error.log，格式：时间戳 + 模块名 + 错误内容

    落盘经 core.error_log：脱敏、按 UTC 日轮转、保留期/单日/总量上限与
    runtime_warnings 台账同值；本文件不是全量 ERROR 视图，见 core/error_log.py 顶部说明。
    """
    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        error_text = traceback.format_exc()
        line = f"[{timestamp}] [{module_name}] {type(error).__name__}: {error}\n{error_text}\n"
        from core import error_log
        error_log.append(line)
    except Exception:
        # 日志本身写失败，只能打印到控制台，不再抛出
        logging.error(f"无法写入错误日志文件: {traceback.format_exc()}")


def log_error(module_name: str, error: Exception):
    """供其他模块直接调用：只记录日志，不重试。

    E0-00 接入点：同时把异常经 core.errors 标准化，在日志行上附稳定
    error code / category（有 trace 上下文时才附 trace_id，不伪造）。
    标准化失败绝不影响原有日志行为。
    """
    try:
        from core.errors import normalize_error
        info = normalize_error(error, source=module_name, operation="log_error")
        suffix = f" code={info.code} category={info.category}"
        if info.trace_id:
            suffix += f" trace_id={info.trace_id}"
        logging.error(f"[{module_name}] {type(error).__name__}: {error}{suffix}")
    except Exception:
        logging.error(f"[{module_name}] {type(error).__name__}: {error}")
    _write_error_log(module_name, error)
