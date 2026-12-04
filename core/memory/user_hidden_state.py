"""Compatibility facade for user hidden-state schema and operations.

Public import paths remain stable; implementation lives in focused modules.
"""
from __future__ import annotations

from core.memory import user_hidden_state_schema as _schema
from core.memory import user_hidden_state_dynamics as _dynamics
from core.memory import user_hidden_state_projection as _projection
from core.facade_compat import bind_module_functions as _bind_module_functions

for _module in (_schema, _dynamics, _projection):
    globals().update({
        _name: getattr(_module, _name)
        for _name in vars(_module)
        if not _name.startswith("__")
    })

# Keep class instances/constants singletons while preserving facade monkeypatches.
_bind_module_functions(globals(), _schema, _dynamics, _projection)

del _module, _bind_module_functions
