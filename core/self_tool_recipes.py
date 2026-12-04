"""Compatibility facade for character-owned declarative tool recipes."""
from core.character_self_tools import *  # noqa: F401,F403
import core.character_self_tools as _impl
from core.facade_compat import bind_module_functions
bind_module_functions(globals(), _impl)
