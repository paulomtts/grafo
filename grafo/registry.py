"""
Name registries for node coroutines ("tasks") and hook callables.

Functions are stored by name so that a saved run can name a function and a
restored run can find the function again from that name. A name is given
explicitly (decorators, `register()`), or, for an executor with
`auto_register=True`, is the function's automatic name `module.qualname`.
"""

import types
from collections.abc import Callable
from typing import Any, ClassVar, TypeVar, overload

from .errors import UnregisteredTaskError


def _same(stored: Callable[..., Any], fn: Callable[..., Any]) -> bool:
    """
    True when `fn` is the stored object. Bound methods are compared with
    `==` (equal when `__func__` and `__self__` match), because each attribute
    access makes a new bound method object.
    """
    if stored is fn:
        return True
    if isinstance(stored, types.MethodType) and isinstance(fn, types.MethodType):
        return stored == fn
    return False


def _redefined(stored: Callable[..., Any], fn: Callable[..., Any]) -> bool:
    """
    True when `fn` is a new definition of the stored module-level function:
    both are plain functions with the same `__module__` and `__qualname__`,
    as after `importlib.reload()` or a re-run notebook cell. Functions made
    inside another function (`<locals>`, lambdas) never count, since one
    factory makes many different functions with the same qualname.
    """
    if not (
        isinstance(stored, types.FunctionType) and isinstance(fn, types.FunctionType)
    ):
        return False
    qualname = fn.__qualname__
    if "<locals>" in qualname or "<lambda>" in qualname:
        return False
    return (stored.__module__, stored.__qualname__) == (fn.__module__, qualname)


def _automatic_name(fn: Callable[..., Any]) -> str:
    """
    The automatic name of `fn`: `module.qualname`. Only a plain function
    defined at module level or in a class body has one. Raises
    `_NoAutomaticName` with the reason otherwise.
    """
    if isinstance(fn, types.MethodType):
        raise _NoAutomaticName(
            "it is a bound method, and a name cannot identify the object it is bound to"
        )
    if not isinstance(fn, types.FunctionType):
        raise _NoAutomaticName(
            f"it is not a plain function (it is a {type(fn).__name__})"
        )
    module = fn.__module__
    qualname = fn.__qualname__
    if "<lambda>" in qualname:
        raise _NoAutomaticName("it is a lambda")
    if "<locals>" in qualname:
        raise _NoAutomaticName(
            "it is defined inside another function, so its name does not "
            "identify one function"
        )
    if not isinstance(module, str) or not module:
        raise _NoAutomaticName("it has no module name")
    if module == "__main__":
        raise _NoAutomaticName(
            "it is defined in __main__, which is a different module in another process"
        )
    return f"{module}.{qualname}"


class _NoAutomaticName(ValueError):
    """`fn` cannot get an automatic name; the message says why."""


class _AutomaticNameTaken(ValueError):
    """The automatic name of `fn` belongs to another function."""

    def __init__(self, name: str, other: Callable[..., Any]) -> None:
        super().__init__(name)
        self.name = name
        self.other = other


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

        Registering the identical object under the same name again is a no-op
        (for a bound method: the same function on the same object). A new
        definition of the same module-level function (same `__module__` and
        `__qualname__`, as after `importlib.reload()`) replaces the stored
        one. Any other object under a taken name, or the same object under a
        second name, raises `ValueError` and leaves the registry unchanged.
        """
        if not isinstance(name, str):
            raise TypeError(
                f"{cls._kind} name must be a str, got {type(name).__name__}"
            )
        if not name:
            raise ValueError(f"{cls._kind} name must not be empty")
        if name in cls._registry:
            if _same(cls._registry[name], fn):
                return
            if not _redefined(cls._registry[name], fn):
                raise ValueError(
                    f"{name!r} is already registered in the {cls._kind} registry"
                )
        for other_name, stored in cls._registry.items():
            if other_name != name and _same(stored, fn):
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
        Return the name under which this exact object (by identity; a bound
        method by `==`) is stored.
        """
        for name, stored in cls._registry.items():
            if _same(stored, fn):
                return name
        label = getattr(fn, "__qualname__", None) or repr(fn)
        raise UnregisteredTaskError(
            f"{label} is not registered in the {cls._kind} registry"
        )

    @classmethod
    def _name_or_register(cls, fn: Callable[..., Any]) -> str:
        """
        The name of `fn` for a save with `auto_register` on. An explicit
        name wins: if `fn` is stored under any name, that name. Else `fn`
        is stored under its automatic name `module.qualname` and that name
        is returned. A new definition of the same function (same module and
        qualname) replaces the stored one, as in `register()`.

        Raises:
            _NoAutomaticName: `fn` has no automatic name.
            _AutomaticNameTaken: another function holds the automatic name.
        """
        for name, stored in cls._registry.items():
            if _same(stored, fn):
                return name
        name = _automatic_name(fn)
        holder = cls._registry.get(name)
        if holder is not None and not _redefined(holder, fn):
            raise _AutomaticNameTaken(name, holder)
        cls._registry[name] = fn
        return name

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


F = TypeVar("F", bound=Callable[..., Any])


@overload
def task(arg: F) -> F: ...


@overload
def task(arg: str | None = None) -> Callable[[F], F]: ...


def task(arg: Any = None) -> Any:
    """
    Register a node coroutine in `TaskRegistry` and return it unchanged.

    Forms: `@task` (name is `fn.__name__`), `@task("name")`, `@task()`.
    """
    return _decorator(TaskRegistry, arg)


@overload
def hook(arg: F) -> F: ...


@overload
def hook(arg: str | None = None) -> Callable[[F], F]: ...


def hook(arg: Any = None) -> Any:
    """
    Register a hook callable in `HookRegistry` and return it unchanged.

    Forms: `@hook` (name is `fn.__name__`), `@hook("name")`, `@hook()`.
    """
    return _decorator(HookRegistry, arg)


def _module_functions(modules: Any) -> dict[str, Callable[..., Any]]:
    """
    The plain functions defined in `modules` (module objects the host
    imported), by automatic name: module-level functions and the functions
    in the bodies of the module's classes (also static methods), nested
    classes too. Imported names that belong to another module are skipped.
    Never imports anything and never resolves a name.

    Raises:
        TypeError: `modules` is a module or a str, or holds something that
            is not a module object.
    """
    if isinstance(modules, (types.ModuleType, str)) or not _iterable(modules):
        raise TypeError(
            "auto_register_from takes a list of module objects that you "
            f"imported, got {type(modules).__name__}"
        )
    found: dict[str, Callable[..., Any]] = {}
    for module in modules:
        if not isinstance(module, types.ModuleType):
            raise TypeError(
                "auto_register_from takes a list of module objects that you "
                f"imported, got an item of type {type(module).__name__}"
            )
        _collect(module.__name__, "", vars(module), found)
    return found


def _iterable(value: Any) -> bool:
    try:
        iter(value)
    except TypeError:
        return False
    return True


def _collect(
    module: str, prefix: str, namespace: Any, found: dict[str, Callable[..., Any]]
) -> None:
    """Adds the functions of one namespace (a module or a class body)."""
    for key, value in list(namespace.items()):
        if isinstance(value, staticmethod):
            value = value.__func__
        if isinstance(value, types.FunctionType):
            if value.__module__ != module or value.__qualname__ != prefix + key:
                continue
            try:
                found[_automatic_name(value)] = value
            except _NoAutomaticName:
                continue
        elif isinstance(value, type):
            if value.__module__ == module and value.__qualname__ == prefix + key:
                _collect(module, f"{prefix}{key}.", vars(value), found)
