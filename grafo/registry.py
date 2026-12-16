"""
Name registries for node coroutines ("tasks") and hook callables.

Functions are stored by name so that later features can save a function as its
name and find the function again from that name.
"""

from collections.abc import Callable
from typing import Any, ClassVar

from .errors import UnregisteredTaskError


class _BaseRegistry:
    """
    Shared behavior for the name registries. Not meant to be instantiated.

    Every subclass MUST define its own `_registry` dict; a dict defined only
    here would be shared between all subclasses.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]]
    _kind: ClassVar[str]

    @classmethod
    def register(cls, name: str, fn: Callable[..., Any]) -> None:
        """
        Store `fn` under `name`.

        Registering the identical object under the same name again is a no-op.
        A different object under a taken name, or the same object under a
        second name, raises `ValueError` and leaves the registry unchanged.
        """
        if not isinstance(name, str):
            raise TypeError(
                f"{cls._kind} name must be a str, got {type(name).__name__}"
            )
        if not name:
            raise ValueError(f"{cls._kind} name must not be empty")
        if name in cls._registry:
            if cls._registry[name] is fn:
                return
            raise ValueError(
                f"{name!r} is already registered in the {cls._kind} registry"
            )
        for other_name, stored in cls._registry.items():
            if stored is fn:
                raise ValueError(
                    f"{fn!r} is already registered in the {cls._kind} registry "
                    f"as {other_name!r}; cannot also register it as {name!r}"
                )
        cls._registry[name] = fn

    @classmethod
    def get(cls, name: str) -> Callable[..., Any]:
        """
        Return the object stored under `name`.
        """
        if name not in cls._registry:
            raise UnregisteredTaskError(
                f"{name!r} is not registered in the {cls._kind} registry"
            )
        return cls._registry[name]

    @classmethod
    def name_of(cls, fn: Callable[..., Any]) -> str:
        """
        Return the name under which this exact object (by identity) is stored.
        """
        for name, stored in cls._registry.items():
            if stored is fn:
                return name
        label = getattr(fn, "__qualname__", None) or repr(fn)
        raise UnregisteredTaskError(
            f"{label} is not registered in the {cls._kind} registry"
        )

    @classmethod
    def clear(cls) -> None:
        """
        Remove every entry from this registry only.
        """
        cls._registry = {}


class TaskRegistry(_BaseRegistry):
    """
    Registry for node coroutines. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _kind: ClassVar[str] = "task"


class HookRegistry(_BaseRegistry):
    """
    Registry for hook callables. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _kind: ClassVar[str] = "hook"


def _register_by_own_name(
    registry: type[_BaseRegistry], fn: Callable[..., Any]
) -> Callable[..., Any]:
    name = getattr(fn, "__name__", None)
    if not isinstance(name, str):
        raise TypeError(
            f"{fn!r} has no __name__; pass an explicit name, "
            f"e.g. @grafo.{registry._kind}('name')"
        )
    registry.register(name, fn)
    return fn


def _decorator(registry: type[_BaseRegistry], arg: Any) -> Any:
    if isinstance(arg, str):
        name = arg

        def register_named(fn: Callable[..., Any]) -> Callable[..., Any]:
            registry.register(name, fn)
            return fn

        return register_named
    if callable(arg):
        return _register_by_own_name(registry, arg)
    if arg is None:

        def register_default(fn: Callable[..., Any]) -> Callable[..., Any]:
            return _register_by_own_name(registry, fn)

        return register_default
    raise TypeError(
        f"grafo.{registry._kind} expects a name (str) or a callable, "
        f"got {type(arg).__name__}"
    )


def task(arg: Any = None) -> Any:
    """
    Register a node coroutine in `TaskRegistry` and return it unchanged.

    Forms: `@task` (name is `fn.__name__`), `@task("name")`, `@task()`.
    """
    return _decorator(TaskRegistry, arg)


def hook(arg: Any = None) -> Any:
    """
    Register a hook callable in `HookRegistry` and return it unchanged.

    Forms: `@hook` (name is `fn.__name__`), `@hook("name")`, `@hook()`.
    """
    return _decorator(HookRegistry, arg)
