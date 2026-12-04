"""

DataPaths：路径定义与沙盒类（实现层）。

胶水层保留于 core/sandbox.py；迁移辅助函数位于 core/migration.py。

"""



import logging

import os

import re

import shutil

from datetime import datetime

from pathlib import Path



from core.data_path_primitives import (

    CharacterIdError,

    character_id_collision_key,

    safe_character_id,

    safe_user_id,

    checked_character_path as _checked_character_path,

)

from core.test_data_guard import assert_production_identity_allowed



logger = logging.getLogger(__name__)



_CONFIG_PATH = Path(

    os.environ.get("PRESENCEKIT_CONFIG_PATH", Path(__file__).parent.parent / "config.yaml")

)

_BUNDLED_ROOT = Path("bundled")

_USERDATA_ROOT = Path("userdata")


def _read_default_char_id(config_path: Path | None = None) -> str:

    """Read character.default from config.yaml once at import time.



    Callers that omit char_id will use this value, so changing config.yaml

    character.default naturally propagates to all path defaults — no more

    silent fallback to a private deployment id on multi-character deployments.

    Falls back to 'default' only if config is empty or unreadable (startup edge case).

    """

    try:

        import yaml as _yaml

        selected_path = _CONFIG_PATH if config_path is None else config_path

        cfg = _yaml.safe_load(selected_path.read_text(encoding="utf-8")) or {}

        default = cfg.get("character", {}).get("default") or ""

        return default if default else "default"

    except Exception:

        return "default"





_DEFAULT_CHAR_ID: str = _read_default_char_id()



# 公开导出别名（Brief 25 P1）：外部模块的 `char_id: str = ...` 默认参数统一 import 这个，

# 而不是各自硬编码字面量 "yexuan"。语义不变，值在 import 时冻结自 character.default。

DEFAULT_CHAR_ID: str = _DEFAULT_CHAR_ID



# ── 多角色布局开关（三者均已翻至 v1，legacy 分支已删除，见下方断言）───────────────

# S5 将 character_inner 类翻至 v1（global → per_char）；

# S6 将 reality 类翻至 v1（per_user → per_char_user）：

#     新布局 data/memory/{char_id}/{uid}/ 内存放各类型文件；dream 类另定。

_LAYOUT_CHARACTER_INNER: str = "v1"   # S5: global → characters/{char_id}/inner/

_LAYOUT_REALITY: str         = "v1"   # S6: per_user → memory/{char_id}/{uid}/

_LAYOUT_DREAM: str           = "v1"



# Brief 35：三个开关的 legacy 分支已删除（全部长期跑在 v1），开关常量本身保留但收窄为

# 启动断言——下个大版本再删常量本体。若看到这个 AssertionError，说明有人把值改回了

# "legacy"，但对应的 legacy 路径分支已经不存在了。

assert _LAYOUT_CHARACTER_INNER == "v1", "_LAYOUT_CHARACTER_INNER legacy 分支已删除，只支持 v1"

assert _LAYOUT_REALITY == "v1", "_LAYOUT_REALITY legacy 分支已删除，只支持 v1"

assert _LAYOUT_DREAM == "v1", "_LAYOUT_DREAM legacy 分支已删除，只支持 v1"





def _safe_authored_component(value: str) -> str:

    """Validate one user-authored filename component without ASCII-only policy."""

    component = str(value)

    if not component or component in {".", ".."} or Path(component).name != component:

        raise ValueError(f"unsafe authored asset component: {value!r}")

    return component





def _read_config_mode() -> str:

    try:

        import yaml

        with open(_CONFIG_PATH, encoding="utf-8") as f:

            cfg = yaml.safe_load(f) or {}

        return cfg.get("mode", "production")

    except Exception:

        return "production"





def _facade_setting(name: str, fallback):
    """Read mutable compatibility settings from the public facade when present."""
    import sys
    facade = sys.modules.get("core.data_paths")
    return getattr(facade, name, fallback) if facade is not None else fallback
