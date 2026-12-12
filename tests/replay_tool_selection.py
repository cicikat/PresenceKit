"""Local Ollama replay on public fixtures. Stops at tool selection. No dispatch or writes."""
import argparse
import json
from urllib.request import build_opener, ProxyHandler, Request

from tests import conftest  # public example config before any application import
from core.tool_dispatcher import _TOOL_REGISTRY as REGISTRY
from core.tool_discovery import ToolDiscovery

CASES = [
    ("列出你给自己定的长期目标。", "manage_goal"),
    ("查查你自己接下来设了哪些唤醒时间。", "list_self_wakeups"),
    ("列出云沙盒里的后台任务。", "list_sandbox_tasks"),
    ("查一下云沙盒任务 task_demo 的状态。", "get_sandbox_task"),
    ("读取授权工作区 demo 下 notes.md 的正文。", "device_file_read"),
    ("在工作区 demo 查找名字叫 plan.txt 的文件。", "device_file_find_name"),
    ("查一下密码保险箱里保存了哪些凭据，只看元数据。", "list_vault_credentials"),
    ("请用视觉模型检查已有图片的排版，图片指纹是 " + "a" * 64, "inspect_image"),
    ("只重读上次图片识别的描述。", "reread_image"),
    ("列出我之前请你设的提醒。", "list_reminders"),
    ("列出以前交给我下载的文件。", "list_artifacts"),
    ("对本地网页预览会话 demo 截一张图。", "browser_screenshot"),
]


def replay(prompt, target, ask):
    tools = [{"type": "function", "function": {"name": name, "description": spec["description"],
              "parameters": spec["parameters"]}} for name, spec in REGISTRY.items()
             if name in {goal for _, goal in CASES}]
    d = ToolDiscovery(tools, REGISTRY)
    entry = "load_tools_" + REGISTRY[target].get("discovery_group", REGISTRY[target]["category"])
    messages = [{"role": "system", "content":
                 d.guidance()}, {"role": "user", "content": prompt}]
    total, path = 0, []
    for _ in range(3):
        available = d.schemas()
        result = ask(messages, available)
        total += result["prompt_eval_count"]
        msg = result["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            break
        fn = calls[0]["function"]
        name = fn["name"]
        path.append(name)
        if name not in {row["function"]["name"] for row in available} or len(calls) != 1:
            break
        if not name.startswith("load_tools_"):
            return dict(target=target, first=path[0] == entry, selected=name == target, path=path, tokens=total)
        receipt, ok = d.load(name, fn.get("arguments"))
        if not ok:
            path.append('invalid_loader_arguments')
            break
        messages.extend([msg, {"role": "tool", "tool_name": name, "content": receipt}])
    return dict(target=target, first=path[:1] == [entry], selected=False, path=path, tokens=total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    http = build_opener(ProxyHandler({}))

    def ask(messages, tools):
        body = dict(model=args.model, stream=False, think=False, messages=messages,
                    tools=tools, options=dict(temperature=0, seed=42, num_ctx=8192, num_predict=192))
        request = Request(f"http://127.0.0.1:{args.port}/api/chat", json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        with http.open(request, timeout=240) as response:
            return json.load(response)

    for prompt, target in CASES:
        print(json.dumps(replay(prompt, target, ask)), flush=True)


if __name__ == "__main__":
    main()
