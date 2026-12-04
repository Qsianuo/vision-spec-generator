"""Light Registry 包入口（S1 基础数据层）。

真源：registry/data/*.json。派生模块：registry/_generated.py（由 scripts/gen_registry.py 生成）。
对外只读 API：
    from registry import get_registry, get_type, get_model, get_instance
未知类型/型号/实例抛 UnknownTypeError（禁止静默回退）。

注意：本 __init__ 采用惰性导出（PEP 562），避免在 _generated.py 尚未生成时，
导入 registry.validation（gen_registry 引导阶段）被 loader 的 _generated 依赖阻断。
"""
from __future__ import annotations

_EXPORTS = {
    "REGISTRY_VERSION", "LightType", "LightModel", "LabInstance", "Registry",
    "UnknownTypeError", "build_registry", "load_registry", "get_registry",
    "get_type", "get_model", "get_instance",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name):  # PEP 562 惰性加载
    if name in _EXPORTS:
        from . import loader

        return getattr(loader, name)
    raise AttributeError(f"module 'registry' has no attribute {name!r}")


def __dir__():
    return sorted(list(globals().keys()) + list(_EXPORTS))
