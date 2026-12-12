"""Safe, bounded provider diagnostics. Never expose a free-form response body."""
from __future__ import annotations

import re

MESSAGES = {
    "authentication": "鉴权失败，请核对密钥和访问权限",
    "model_not_found": "找不到指定模型，请核对模型名和可用范围",
    "unsupported_protocol": "模型不支持这个生图入口，请检查协议",
    "insufficient_balance": "服务商余额不足，请充值后重试",
    "rate_limit": "服务商限流，请稍后再试",
    "moderation": "内容审核未通过",
    "network": "连接中断，生成结果未知，请先查看服务商记录",
    "timeout": "请求超时，生成结果未知，请先查看服务商记录",
    "upstream": "上游请求失败",
    "no_image": "响应无图片",
    "invalid_response": "上游未返回有效的生图结果",
    "invalid_image": "图片格式不支持或内容损坏",
    "too_large": "图片体积、尺寸或张数超限",
    "unsafe_url": "图片下载地址未通过安全检查",
    "unsupported_reference": "当前模型或协议不支持参考图，请更换连接",
    "missing_decoder": "当前服务未安装图像解码组件 Pillow",
    "storage": "图片已返回，但附件保存失败，请先检查磁盘和本轮附件上限，勿重复提交",
    "invalid_parameter": "请检查模型名和生图参数",
    "async_failed": "异步生图任务失败或已取消",
}


class GenerationError(ValueError):
    def __init__(self, category, summary="", *, status=None, incompatible=False):
        self.error_category = category
        self.status_code = status
        self.incompatible = incompatible
        self.summary = summary
        self.protocol = ""
        self.cache_hit = self.fallback = False
        super().__init__(MESSAGES[category] + ("：" + summary if summary else ""))


# Only fixed diagnostic phrases may be quoted; arbitrary upstream text may
# contain a reflected Authorization header, prompt, data URI or signed URL.
_PATTERNS = (
    ("moderation", r"content[_ ](?:filter(?:ed)?|policy(?: violation)?|moderation)|safety|blocked|moderation|policy violation|敏感|违规|审核"),
    ("insufficient_balance", r"insufficient[_ ](?:balance|quota|funds|credits?)|quota exceeded|payment required|billing|余额不足|额度不足"),
    ("authentication", r"(?:invalid|incorrect|missing)[_ ](?:api[_ ]?)?(?:key|token)|unauthori[sz]ed|authentication|permission denied|forbidden|access denied|无权限|鉴权|密钥"),
    ("rate_limit", r"rate[_ ]limit(?:ed| exceeded)?|too many requests|限流"),
    ("model_not_found", r"model[_ ]not[_ ]found|unknown model|invalid model|does not exist|no such model|模型不存在|无此模型"),
    ("invalid_parameter", r"unsupported (?:parameter|size|quality)|invalid (?:parameter|size|quality)|unknown parameter|unrecognized request argument"),
    ("unsupported_protocol", r"not supported model for image generation|unsupported[_ ](?:endpoint|protocol)|(?:protocol|endpoint)[_ ](?:is[_ ])?(?:not[_ ]supported|unsupported)|"
     r"(?:model (?:is |does )?(?:not supported|not support)|unsupported model|not supported) (?:on|for|at|by|with) (?:this |the )?(?:endpoint|image generation|(?:/v1/|/)?images/generations|chat completions|(?:/v1/|/)?chat/completions|generatecontent)|"
     r"(?:this )?model does not support (?:image generation|chat completions)|模型不支持(?:该|此)?(?:接口|端点|协议)|不支持(?:该|此)?(?:接口|协议)"),
)


def provider_error(payload, status, *, secret=""):
    error = payload.get("error", payload) if isinstance(payload, dict) else payload
    if isinstance(error, dict):
        message = " ".join(str(error.get(k, ""))[:1024] for k in ("code", "type", "status", "message", "detail"))
    else:
        message = str(error)[:2048]
    if secret:
        message = message.replace(secret, "[hidden]")
    category, excerpt = "upstream", ""
    for kind, pattern in _PATTERNS:
        match = re.search(pattern, message, re.I)
        if match:
            category, excerpt = kind, match[0].lower()
            break
    if status == 401 or (status == 403 and category != "moderation"):
        category = "authentication"
    elif status == 402:
        category = "insufficient_balance"
    elif status == 429 and category != "insufficient_balance":
        category = "rate_limit"
    elif status in (408, 504):
        category = "timeout"
    elif status >= 500:
        category = "upstream"
    summary = f"HTTP {status}" + (" · " + excerpt if excerpt else "")
    return GenerationError(category, summary, status=status, incompatible=(
        (status) in (400, 404) and category == "unsupported_protocol"
    ))
