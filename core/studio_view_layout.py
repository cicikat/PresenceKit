"""Compile declarative pages or a deliberately small HTML/CSS dialect.

Only typed, bounded native presentation data crosses the service boundary.
No network, JS, arbitrary CSS selectors or resource loaders, even at preview.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from core.studio_spaces import SpaceError


def require(condition, message, *, code="view_invalid"):
    if not condition:
        raise SpaceError(code, message)


def _title(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 80 and
            all(c.isprintable() and c not in "<>" for c in value), "标题需 1–80 个可见字符，不能包含标签")
    return value.strip()


def _luminance(color):
    def component(c):
        value = int(c, 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    return sum(component(color[i:i+2]) * weight for i, weight in ((1, .2126), (3, .7152), (5, .0722)))


def normalize(document):
    require(isinstance(document, dict) and document.keys() <= {
        "title", "theme", "columns", "sections", "background", "foreground", "accent"
    }, "只支持 title/theme/columns/sections 和 background/foreground/accent")
    columns = document.get("columns", 1)
    theme = document.get("theme", "paper")
    require(type(columns) is int and 1 <= columns <= 3, "columns 必须为 1–3")
    require(theme in ("paper", "night", "forest", "rose"), "主题请选择 paper/night/forest/rose")
    output = dict(title=_title(document.get("title")), theme=theme, columns=columns, sections=[])
    for key in ("background", "foreground", "accent"):
        if key in document:
            value = document[key]
            require(isinstance(value, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", value),
                    f"{key} 必须是 #RRGGBB")
            output[key] = value.upper()
    require(("background" in output) == ("foreground" in output), "背景色与前景色需成对提供")
    if "background" in output:
        a, b = sorted(_luminance(output[k]) for k in ("background", "foreground"))
        require((b + .05) / (a + .05) >= 4.5, "标题与背景对比度过低，请调整文字颜色")
    sections = document.get("sections")
    require(isinstance(sections, list) and 1 <= len(sections) <= 12, "需要 1–12 个分区")
    seen = set()
    for num, section in enumerate(sections, start=1):
        require(isinstance(section, dict) and section.keys() == {"title", "items"},
                f"第 {num} 区需要 title 和 items")
        items = section["items"]
        require(isinstance(items, list) and 0 < len(items) <= 60 - len(seen),
                f"第 {num} 区不能为空，全页最多 60 个元素")
        slots = []
        for index, slot in enumerate(items, start=1):
            at = f"第 {num} 区第 {index} 项"
            require(isinstance(slot, dict) and slot.keys() <= {"item_id", "preview", "span"},
                    f"{at} 只接受 item_id / preview / span")
            key, preview, span = slot.get("item_id"), slot.get("preview", "title"), slot.get("span", 1)
            require(isinstance(key, str) and re.fullmatch("[a-zA-Z0-9_-]{1,80}", key) and key not in seen,
                    f"{at} 需要不重复的现有元素 ID")
            require(preview in ("title", "excerpt", "full"), f"{at} preview 请选择 title/excerpt/full")
            require(type(span) is int and 1 <= span <= columns, f"{at} span 超出列数")
            seen.add(key)
            slots.append(dict(item_id=key, preview=preview, span=span))
        output["sections"].append(dict(title=_title(section["title"]), items=slots))
    return output


def _tag(node, name, allowed):
    require(node.tag == name and node.attrib.keys() <= allowed and
            not (node.text or "").strip() and not (node.tail or "").strip(),
            f"此处仅接受 <{name}> 和约定属性，不支持脚本、文本正文或外链")


def _css(source, output):
    require(isinstance(source, str) and len(source) <= 512, "CSS 仅支持简短 main 规则")
    if not source.strip():
        return
    match = re.fullmatch(r"\s*main\s*\{([^{}]+)\}\s*", source)
    require(match, "CSS 仅接受 main { ... }")
    keys = {"background-color": "background", "color": "foreground",
            "accent-color": "accent", "column-count": "columns"}
    for declaration in match[1].strip().removesuffix(";").split(";"):
        key, _, val = (v.strip() for v in declaration.partition(":"))
        require(key in keys and keys[key] not in output, "仅支持不重复的 background-color/color/accent-color/column-count")
        if key == "column-count":
            require(val in ("1", "2", "3"), "column-count 必须为 1–3")
            val = int(val)
        output[keys[key]] = val


def compile_template(html, css=""):
    require(isinstance(html, str) and 0 < len(html) <= 16_384 and
            "<!" not in html and "<?" not in html and html.count("<") <= 150,
            "需提供 16 Ki 字符内的模板，禁用声明、实体定义与处理指令")
    try:
        root = ET.fromstring(html)
    except (ET.ParseError, ValueError, UnicodeError) as exc:
        raise SpaceError("view_invalid", "请检查 HTML 标签闭合与属性引号") from exc
    _tag(root, "main", {"title", "data-theme"})
    output = dict(title=root.get("title"), theme=root.get("data-theme", "paper"), sections=[])
    _css(css, output)
    for section in root:
        _tag(section, "section", {"title"})
        items = []
        for node in section:
            _tag(node, "article", {"data-item", "data-preview", "data-span"})
            require(len(node) == 0 and node.get("data-span", "1") in ("1", "2", "3"),
                    "article 必须是空的内容插槽，data-span 为 1–3")
            items.append(dict(item_id=node.get("data-item"), preview=node.get("data-preview", "title"),
                              span=int(node.get("data-span", "1"))))
        output["sections"].append(dict(title=section.get("title"), items=items))
    return normalize(output)
