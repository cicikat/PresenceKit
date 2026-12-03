"""
LLM 生成参数配置接口（聚合门面）

实现已按能力域拆分到同级子模块，本文件只保留聚合路由与兼容 re-export：
- settings_llm_shared.py   — CONFIG_FILE、配置读写 hook（经门面解析，兼容测试 monkeypatch）
- settings_llm_chat.py     — /llm-params、/llm-debug-requests、base-model、discover、embedding、setup-status
- settings_llm_presets.py  — /model-presets 快照与 preset CRUD、桌面 model-routing、连通性测试
- settings_llm_routing.py  — routing profile CRUD 与角色卡 model_routing 改写
- settings_llm_vision.py   — /vision-params、/image-recognition
- settings_llm_image_gen.py — /image-presets、/inference-gpu-limits、/image-gen-presets
- settings_llm_stt.py      — /stt-presets、/stt-vocabulary

所有 URL 路径、method、scope 鉴权与响应体与拆分前 100% 一致；
admin_server.py 仍挂载本模块的 router（prefix=""）。
"""

import json  # noqa: F401  (拆分前模块级名，保留兼容)
import logging  # noqa: F401

from fastapi import APIRouter

from admin.routers import settings_llm_chat as _chat
from admin.routers import settings_llm_image_gen as _image_gen
from admin.routers import settings_llm_presets as _presets
from admin.routers import settings_llm_routing as _routing
from admin.routers import settings_llm_stt as _stt
from admin.routers import settings_llm_vision as _vision
from admin.routers.settings_llm_shared import (  # noqa: F401
    CONFIG_FILE,
    _mask_presets,
    _persist_model_presets,
    _require_model_presets_block,
    _validate_decision_routes,
    config_file,
    facade_override,
    get_config,
    read_config_file,
    write_config_file,
)
from core import character_context  # noqa: F401  (拆分前模块级名，保留兼容)
from core.config_loader import get_config_path  # noqa: F401

logger = logging.getLogger(__name__)

router = APIRouter()
from admin.routers.image_generation_controls import router as image_controls_router
router.include_router(image_controls_router)
router.include_router(_chat.router)
router.include_router(_vision.router)
router.include_router(_image_gen.router)
router.include_router(_presets.router)
router.include_router(_routing.router)
router.include_router(_stt.router)

# ---------------------------------------------------------------------------
# 兼容 re-export：现有单测直接导入/调用的 Schema、路由函数与内部 helper
# ---------------------------------------------------------------------------
from admin.routers.settings_llm_chat import (  # noqa: F401,E402
    BaseModelUpdate,
    EmbeddingSettingsUpdate,
    LlmDebugRequestsUpdate,
    LlmParamsUpdate,
    ModelDiscoveryRequest,
    discover_models,
    get_base_model,
    get_embedding_settings,
    get_llm_debug_requests,
    get_llm_params,
    get_setup_status,
    update_base_model,
    update_embedding_settings,
    update_llm_debug_requests,
    update_llm_params,
)
from admin.routers.settings_llm_image_gen import (  # noqa: F401,E402
    ImageGenPresetUpsert,
    ImagePresetUpsert,
    ImageRoutesUpdate,
    delete_image_gen_preset,
    delete_image_preset,
    get_image_gen_presets,
    get_image_presets,
    get_inference_gpu_limits,
    set_image_gen_enabled,
    update_image_routes,
    update_inference_gpu_limits,
    upsert_image_gen_preset,
    upsert_image_preset,
)
from admin.routers.settings_llm_presets import (  # noqa: F401,E402
    ActiveRoutingUpdate,
    DefaultPresetUpdate,
    PresetRename,
    PresetUpsert,
    get_decision_observability,
    get_desktop_model_routing,
    get_model_presets,
    list_routing_profiles,
    rename_preset,
    delete_preset,
    set_active_routing,
    set_default_preset,
    set_desktop_model_routing,
    test_preset_connectivity,
    upsert_preset,
)
from admin.routers.settings_llm_presets import (  # noqa: F401,E402
    active_character_routing_override as _active_character_routing_override,
)
from admin.routers.settings_llm_routing import (  # noqa: F401,E402
    rewrite_character_model_routing as _rewrite_character_model_routing,
    delete_routing_profile,
    rename_routing_profile,
    upsert_routing_profile,
)
from admin.routers.settings_llm_stt import (  # noqa: F401,E402
    SttConnection,
    SttPurpose,
    SttVocabularyEntry,
    SttVocabularyUpdate,
    get_stt_presets,
    get_stt_vocabulary,
    save_stt_preset,
    save_stt_route,
    save_stt_vocabulary,
)
from admin.routers.settings_llm_vision import (  # noqa: F401,E402
    ImageRecognitionUpdate,
    VisionParamsUpdate,
    get_image_recognition,
    get_vision_params,
    test_image_connection,
    update_image_recognition,
    update_vision_params,
)
