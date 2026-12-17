"""
Name registries for node coroutines ("tasks") and hook callables.

Functions are stored by name so that a saved run can name a function and a
restored run can find the function again from that name. A name is given
explicitly (decorators, `register()`), or, for an executor with
`auto_register=True`, is the function's automatic name `module.qualname`.
"""

import inspect
import sys
import threading
import types
from collections.abc import Callable
from typing import Any, ClassVar, TypeVar, overload

from .errors import UnregisteredTaskError

# ? REASON: the registries are process-wide, and a save with auto_register
# writes them, so saves in several threads must not iterate a dict while
# another thread changes it. One lock for both registries; it is reentrant
# because the decorators call register() which may be called under it.
_LOCK = threading.RLock()

# ? REASON: type() checks, not isinstance(): isinstance() reads `__class__`,
# which runs code on lazy proxies and lets an object pose as a function.
_ASYNC_FLAGS = inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
_MISSING = object()


def _same(stored: Callable[..., Any], fn: Callable[..., Any]) -> bool:
    """
    True when `fn` is the stored object. Bound methods are compared with
    `==` (equal when `__func__` and `__self__` match), because each attribute
    access makes a new bound method object.
    """
    if stored is fn:
        return True
    if type(stored) is types.MethodType and type(fn) is types.MethodType:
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
    if not (type(stored) is types.FunctionType and type(fn) is types.FunctionType):
        return False
    qualname = fn.__qualname__
    if "<locals>" in qualname or "<lambda>" in qualname:
        return False
    return (stored.__module__, stored.__qualname__) == (fn.__module__, qualname)


def _found_at(module: str, qualname: str) -> Any:
    """
    The object stored at `module.qualname` in an already-imported module, or
    `_MISSING`. Reads `sys.modules` and the `vars()` of the module and of
    class bodies only: it never imports, never calls `getattr()` and never
    runs a descriptor. A static method found in a class body is unwrapped.
    """
    found: Any = sys.modules.get(module)
    if found is None or not issubclass(type(found), types.ModuleType):
        return _MISSING
    parts = qualname.split(".")
    namespace = vars(found)
    for part in parts[:-1]:
        found = namespace.get(part, _MISSING)
        if not issubclass(type(found), type):
            return _MISSING
        namespace = vars(found)
    found = namespace.get(parts[-1], _MISSING)
    if type(found) is staticmethod:
        found = found.__func__
    return found


def _automatic_name(fn: Callable[..., Any]) -> str:
    """
    The automatic name of `fn`: `module.qualname`. Only a plain function
    that is itself stored at that path, at module level or in a class body
    of an imported module, has one. Raises `_NoAutomaticName` with the
    reason otherwise.
    """
    kind = type(fn)
    if kind is types.MethodType:
        raise _NoAutomaticName(
            "it is a bound method, and a name cannot identify the object it is "
            "bound to (this includes classmethods)"
        )
    if kind is not types.FunctionType:
        raise _NoAutomaticName(f"it is not a plain function (it is a {kind.__name__})")
    module = fn.__module__
    qualname = fn.__qualname__
    if "<lambda>" in qualname:
        raise _NoAutomaticName("it is a lambda")
    if "<locals>" in qualname:
        raise _NoAutomaticName(
            "it is defined inside another function, so its name does not "
            "identify one function"
        )
    if type(module) is not str or not module:
        raise _NoAutomaticName("it has no module name")
    if module == "__main__":
        raise _NoAutomaticName(
            "it is defined in __main__, which is a different module in another process"
        )
    name = f"{module}.{qualname}"
    if module not in sys.modules:
        raise _NoAutomaticName(
            f"its module {module!r} is not imported, so the name {name!r} "
            "cannot be checked"
        )
    if _found_at(module, qualname) is not fn:
        raise _NoAutomaticName(
            f"it is not the function found at {name!r}; wrapped or generated "
            "functions (functools.wraps wrappers, functions made by a factory "
            "or in a loop) share a name with another function and need an "
            "explicit name"
        )
    return name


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

    Every subclass MUST define its own `_registry` dict and `_automatic`
    set; ones defined only here would be shared between all subclasses.
    Every read and write holds `_LOCK`.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]]
    # ? REASON: names added by auto_register, which an explicit name replaces.
    _automatic: ClassVar[set[str]]
    _kind: ClassVar[str]

    @classmethod
    def register(cls, name: str, fn: Callable[..., Any]) -> None:
        """
        Store `fn` under `name`.

        Registering the identical object under the same name again is a no-op
        (for a bound method: the same function on the same object). A new
        definition of the same module-level function (same `__module__` and
        `__qualname__`, as after `importlib.reload()`) replaces the stored
        one. If `auto_register` stored `fn` under its automatic name, that
        entry is replaced by `name`. Any other object under a taken name, or
        the same object under a second explicit name, raises `ValueError`
        and leaves the registry unchanged.
        """
        if not isinstance(name, str):
            raise TypeError(
                f"{cls._kind} name must be a str, got {type(name).__name__}"
            )
        if not name:
            raise ValueError(f"{cls._kind} name must not be empty")
        with _LOCK:
            registry = cls._registry
            if name in registry:
                if _same(registry[name], fn):
                    cls._automatic.discard(name)
                    return
                if not _redefined(registry[name], fn):
                    raise ValueError(
                        f"{name!r} is already registered in the {cls._kind} registry"
                    )
            automatic = []
            for other_name, stored in registry.items():
                if other_name != name and _same(stored, fn):
                    if other_name not in cls._automatic:
                        raise ValueError(
                            f"{fn!r} is already registered in the {cls._kind} "
                            f"registry as {other_name!r}; cannot also register "
                            f"it as {name!r}"
                        )
                    automatic.append(other_name)
            for other_name in automatic:
                del registry[other_name]
                cls._automatic.discard(other_name)
            cls._automatic.discard(name)
            registry[name] = fn

    @classmethod
    def get(cls, name: str) -> Callable[..., Any]:
        """
        Return the object stored under `name`.
        """
        with _LOCK:
            fn = cls._registry.get(name, _MISSING)
        if fn is _MISSING:
            raise UnregisteredTaskError(
                f"{name!r} is not registered in the {cls._kind} registry"
            )
        return fn  # type: ignore[return-value]

    @classmethod
    def _find(cls, fn: Callable[..., Any]) -> str | None:
        """The name `fn` is stored under, or None. Call with `_LOCK` held."""
        for name, stored in cls._registry.items():
            if _same(stored, fn):
                return name
        return None

    @classmethod
    def name_of(cls, fn: Callable[..., Any]) -> str:
        """
        Return the name under which this exact object (by identity; a bound
        method by `==`) is stored.
        """
        with _LOCK:
            name = cls._find(fn)
        if name is not None:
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
        is returned. The entry of an older definition at that name (same
        module and qualname, not the function stored there now, as after
        `importlib.reload()`) is replaced, because `fn` is the function now
        at that path.

        Raises:
            _NoAutomaticName: `fn` has no automatic name.
            _AutomaticNameTaken: another function holds the automatic name.
        """
        with _LOCK:
            known = cls._find(fn)
            if known is not None:
                return known
            name = _automatic_name(fn)
            holder = cls._registry.get(name)
            if holder is not None and not _redefined(holder, fn):
                raise _AutomaticNameTaken(name, holder)
            cls._registry[name] = fn
            if holder is None or name in cls._automatic:
                cls._automatic.add(name)
            return name

    @classmethod
    def clear(cls) -> None:
        """
        Remove every entry from this registry only.
        """
        with _LOCK:
            cls._registry = {}
            cls._automatic = set()


class TaskRegistry(_BaseRegistry):
    """
    Registry for node coroutines. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _automatic: ClassVar[set[str]] = set()
    _kind: ClassVar[str] = "task"


class HookRegistry(_BaseRegistry):
    """
    Registry for hook callables. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _automatic: ClassVar[set[str]] = set()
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
    The async functions (coroutine and async generator functions) defined in
    `modules`, module objects the host imported, by automatic name:
    module-level functions and the functions in the bodies of the module's
    classes (also static methods), nested classes too. An entry must be
    stored at its own `module.qualname`, so imported names and aliases are
    skipped. Anything else is skipped silently. Uses `type()`, never
    `isinstance()`, so lazy proxies are never evaluated. Never imports
    anything and never resolves a name.

    Raises:
        TypeError: `modules` is a module or a str, or holds something that
            is not a module object.
    """
    kind = type(modules)
    if issubclass(kind, (types.ModuleType, str)) or not hasattr(kind, "__iter__"):
        raise TypeError(
            "auto_register_from takes a list of module objects that you "
            f"imported, got {kind.__name__}"
        )
    found: dict[str, Callable[..., Any]] = {}
    for module in list(modules):
        if not issubclass(type(module), types.ModuleType):
            raise TypeError(
                "auto_register_from takes a list of module objects that you "
                f"imported, got an item of type {type(module).__name__}"
            )
        name = vars(module).get("__name__")
        if type(name) is str:
            _collect(name, "", vars(module), found)
    return found


def _collect(
    module: str, prefix: str, namespace: Any, found: dict[str, Callable[..., Any]]
) -> None:
    """Adds the async functions of one namespace (a module or a class body)."""
    for key, value in list(namespace.items()):
        if type(key) is not str:
            continue
        qualname = prefix + key
        if type(value) is staticmethod:
            value = value.__func__
        kind = type(value)
        if kind is types.FunctionType:
            if (
                value.__module__ == module
                and value.__qualname__ == qualname
                and value.__code__.co_flags & _ASYNC_FLAGS
            ):
                found[f"{module}.{qualname}"] = value
        elif issubclass(kind, type):
            body = vars(value)
            if (
                body.get("__module__") == module
                and type.__dict__["__qualname__"].__get__(value) == qualname
            ):
                _collect(module, f"{qualname}.", body, found)
