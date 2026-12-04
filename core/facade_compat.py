"""Explicit function rebinding for backwards-compatible module facades."""
from types import FunctionType, ModuleType


def bind_module_functions(namespace: dict, *modules: ModuleType) -> None:
    """Bind module-owned functions to an explicitly supplied facade namespace.

    Keeping the facade dictionary as ``__globals__`` preserves existing
    monkeypatch seams when implementation functions move into focused modules.
    State and classes are deliberately not copied; facades must re-export the
    original objects explicitly.
    """
    facade_name = namespace.get("__name__")
    for module in modules:
        for name, function in vars(module).items():
            if not isinstance(function, FunctionType) or function.__module__ != module.__name__:
                continue
            rebound = FunctionType(
                function.__code__,
                namespace,
                function.__name__,
                function.__defaults__,
                function.__closure__,
            )
            rebound.__kwdefaults__ = function.__kwdefaults__
            rebound.__annotations__ = dict(function.__annotations__)
            rebound.__dict__.update(function.__dict__)
            rebound.__doc__ = function.__doc__
            rebound.__module__ = facade_name
            rebound.__qualname__ = function.__qualname__
            namespace[name] = rebound
