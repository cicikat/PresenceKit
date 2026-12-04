"""DataPaths compatibility facade and secure sandbox root implementation."""
import logging, shutil
from pathlib import Path
from datetime import datetime
from core.data_path_primitives import CharacterIdError, character_id_collision_key, safe_character_id, safe_user_id, checked_character_path, checked_character_path as _checked_character_path
from core._data_paths_shared import DEFAULT_CHAR_ID, _DEFAULT_CHAR_ID, _safe_authored_component, _read_config_mode, _read_default_char_id as _read_default_char_id_impl, _LAYOUT_CHARACTER_INNER, _LAYOUT_REALITY, _LAYOUT_DREAM, _CONFIG_PATH, _BUNDLED_ROOT, _USERDATA_ROOT

def _read_default_char_id() -> str:
    """Keep the legacy reader importable and honor facade config overrides."""
    return _read_default_char_id_impl(_CONFIG_PATH)

logger = logging.getLogger(__name__)
from core.data_paths_authored import AuthoredPathsAccessor
from core.data_paths_dream import DreamPathsAccessor
from core.data_paths_reality import RealityPathsAccessor
from core.data_paths_reality_extra import RealityExtraPathsAccessor

class DataPaths(AuthoredPathsAccessor, DreamPathsAccessor, RealityPathsAccessor, RealityExtraPathsAccessor):
    """Stable public path API; implementations are composed by storage domain."""
    def __init__(
        self,
        mode: str | None = None,
        test_session_id: str | None = None,
        project_root: str | Path | None = None,
    ):
        if mode is None:
            mode = _read_config_mode()
        self.mode = mode
        self._project_root = (
            Path(project_root).expanduser().resolve()
            if project_root is not None
            else None
        )

        if mode == "test":
            if test_session_id is None:
                test_session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.test_session_id = safe_user_id(test_session_id)
            relative_base = Path("data") / "test_sandbox" / self.test_session_id
        else:
            self.test_session_id = None
            relative_base = Path("data")
        self._base = self._project_path(relative_base)
    def _project_path(self, relative: Path) -> Path:
        return (
            self._project_root / relative
            if self._project_root is not None
            else relative
        )
    def _p(self, *parts: str | Path) -> Path:
        clean_parts = []
        for part in parts:
            path = Path(part)
            if path.is_absolute() or path.anchor:
                raise ValueError(f"unsafe data path part: {part!r}")
            if any(segment == ".." for segment in path.parts):
                raise ValueError(f"unsafe data path part: {part!r}")
            clean_parts.append(path)

        target = self._base.joinpath(*clean_parts)
        for path in (target, *target.parents):
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError("data path contains a link")
        base_resolved = self._base.resolve()
        target_resolved = target.resolve()
        try:
            target_resolved.relative_to(base_resolved)
        except ValueError as e:
            raise ValueError(f"data path escapes sandbox: {target}") from e
        return target
    def root_dir(self) -> Path:
        """沙盒数据根目录（生产模式 data/，测试模式 data/test_sandbox/{session}/）。
        供需要判断"是否落在沙盒内"的调用方使用（如 fs_browse 的隐式 deny 判断），
        不作为业务写入路径的起点——业务路径一律走本类其他具名方法。
        """
        return self._base


    def test_data_archive_root(self) -> Path:
        """Archive root for confirmed test-only runtime remnants."""
        return self._p("_archive", "test_data")


    def layout_version(self) -> Path:
        """data/layout_version.json — v1 installation/data compatibility baseline."""
        return self._p("layout_version.json")


    def cleanup(self):
        if self.mode != "test":
            raise RuntimeError("只有 test 模式才能执行 cleanup()")
        sandbox_dir = Path("data") / "test_sandbox" / self.test_session_id
        if sandbox_dir.exists():
            shutil.rmtree(sandbox_dir)
            logger.info(f"[sandbox] 已清理沙盒目录: {sandbox_dir}")
        else:
            logger.info(f"[sandbox] 沙盒目录不存在，无需清理: {sandbox_dir}")
