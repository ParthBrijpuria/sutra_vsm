"""Hidden-test isolation: the tests and the agent's code never share a process.

Why: if a test imports the agent's module, that module runs inside pytest and can rewrite
pytest's results (patch the reporter, edit the junit file, exit early with 0). Two lines in a
do-nothing split.py were enough to "pass" all of demo-01's hidden tests.

How: this file is both halves.
- As a pytest plugin (trusted side, `-p vsm_isolate`), it installs an import hook. Any import
  of a module that lives in the agent's folder returns a *proxy*. Every attribute read, call,
  comparison or iteration on a proxy is sent to a separate host process and only plain data
  comes back (numbers, strings, Decimals, dates, lists, dicts...). The assertions, pytest and
  its reporting run only here, where the agent's code never executes.
- As a script (`python -I isolate.py <folder>`, the host), it imports the agent's code and
  answers those requests. Objects that aren't plain data stay in the host and are referred to
  by handle. Exceptions come back by type name and message.

Residual limits (documented, not hidden): a handle compared with a plain value uses the
agent's own __eq__ unless the object is a subclass of a builtin value type (then its plain
value is compared here). Hidden tests should check types (isinstance(x, Decimal)), as ours do.
Callbacks (passing a test function into agent code) aren't supported.
"""

from __future__ import annotations

import base64
import builtins
import datetime as _dt
import json
import operator
import os
import sys
from decimal import Decimal
from fractions import Fraction

# ---------------------------------------------------------------------------------------
# Plain-data codec (both sides). Plain JSON objects never appear except as tags below.
# ---------------------------------------------------------------------------------------

_VALUE_TYPES = (dict, list, tuple, set, frozenset, str, bytes, int, float, bool, Decimal, Fraction,
                _dt.datetime, _dt.date, _dt.time, _dt.timedelta)


def _enc_value(x, enc_other):
    """Encode x if it is EXACTLY a plain type; otherwise call enc_other(x)."""
    t = type(x)
    if x is None or t in (bool, int, str):
        return x
    if t is float:
        return x if x == x and x not in (float("inf"), float("-inf")) else {"$f": repr(x)}
    if t is bytes:
        return {"$b": base64.b64encode(x).decode()}
    if t is list:
        return {"$l": [_enc_value(i, enc_other) for i in x]}
    if t is tuple:
        return {"$t": [_enc_value(i, enc_other) for i in x]}
    if t is set:
        return {"$s": [_enc_value(i, enc_other) for i in x]}
    if t is frozenset:
        return {"$fs": [_enc_value(i, enc_other) for i in x]}
    if t is dict:
        return {"$d": [[_enc_value(k, enc_other), _enc_value(v, enc_other)] for k, v in x.items()]}
    if t is Decimal:
        return {"$dec": str(x)}
    if t is Fraction:
        return {"$frac": str(x)}
    if t is _dt.datetime:
        return {"$dt": x.isoformat()}
    if t is _dt.date:
        return {"$date": x.isoformat()}
    if t is _dt.time:
        return {"$time": x.isoformat()}
    if t is _dt.timedelta:
        return {"$td": [x.days, x.seconds, x.microseconds]}
    return enc_other(x)


def _dec_value(v, dec_other):
    if not isinstance(v, dict):
        return v
    (tag, val), = v.items() if len(v) == 1 else (("$other", v),)
    if tag == "$f":
        return float(val)
    if tag == "$b":
        return base64.b64decode(val)
    if tag == "$l":
        return [_dec_value(i, dec_other) for i in val]
    if tag == "$t":
        return tuple(_dec_value(i, dec_other) for i in val)
    if tag == "$s":
        return {_dec_value(i, dec_other) for i in val}
    if tag == "$fs":
        return frozenset(_dec_value(i, dec_other) for i in val)
    if tag == "$d":
        return {_dec_value(k, dec_other): _dec_value(x, dec_other) for k, x in val}
    if tag == "$dec":
        return Decimal(val)
    if tag == "$frac":
        return Fraction(val)
    if tag == "$dt":
        return _dt.datetime.fromisoformat(val)
    if tag == "$date":
        return _dt.date.fromisoformat(val)
    if tag == "$time":
        return _dt.time.fromisoformat(val)
    if tag == "$td":
        return _dt.timedelta(days=val[0], seconds=val[1], microseconds=val[2])
    return dec_other(v)


OPS = {  # dunder -> how the host applies it (operator functions handle reflection properly)
    "__eq__": operator.eq, "__ne__": operator.ne, "__lt__": operator.lt, "__le__": operator.le,
    "__gt__": operator.gt, "__ge__": operator.ge, "__hash__": hash, "__len__": len,
    "__getitem__": operator.getitem, "__setitem__": operator.setitem, "__delitem__": operator.delitem,
    "__contains__": operator.contains, "__bool__": bool, "__str__": str, "__repr__": repr,
    "__int__": int, "__float__": float, "__index__": operator.index, "__abs__": abs, "__neg__": operator.neg,
    "__pos__": operator.pos, "__add__": operator.add, "__sub__": operator.sub, "__mul__": operator.mul,
    "__truediv__": operator.truediv, "__floordiv__": operator.floordiv, "__mod__": operator.mod,
    "__pow__": operator.pow, "__radd__": lambda a, b: b + a, "__rsub__": lambda a, b: b - a,
    "__rmul__": lambda a, b: b * a, "__rtruediv__": lambda a, b: b / a,
    "__enter__": lambda a: a.__enter__(), "__exit__": lambda a, *x: a.__exit__(*x),
}


# ---------------------------------------------------------------------------------------
# Host side: runs the agent's code, answers requests. Untrusted by design.
# ---------------------------------------------------------------------------------------

def host_main(folder: str) -> None:
    proto_out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)  # the agent's prints go to stderr, never into the protocol
    sys.stdout = sys.stderr
    sys.path.insert(0, folder)
    os.chdir(folder)
    table: dict[int, object] = {}

    def keep(x) -> int:
        table[id(x)] = x
        return id(x)

    def enc_other(x):
        kind = ("module" if type(x).__name__ == "module" else
                "exc_class" if isinstance(x, type) and issubclass(x, BaseException) else
                "class" if isinstance(x, type) else "object")
        out = {"$h": keep(x), "kind": kind, "type": getattr(x if isinstance(x, type) else type(x),
                                                            "__qualname__", "?")}
        if kind == "exc_class":
            out["bases"] = [c.__name__ for c in x.__mro__ if c.__module__ == "builtins"]
        if kind == "object" and isinstance(x, _VALUE_TYPES):
            base = next(c for c in type(x).__mro__ if c in _VALUE_TYPES)
            try:
                out["plain"] = enc(base(x) if base not in (bool,) else bool(x))
            except Exception:  # noqa: BLE001
                pass
        return out

    def enc(x):
        return _enc_value(x, enc_other)

    def dec(v):
        return _dec_value(v, lambda o: table[o["$ref"]])

    for line in sys.stdin:
        req = json.loads(line)
        try:
            op = req["op"]
            if op == "import":
                import importlib
                value = importlib.import_module(req["module"])
            elif op == "getattr":
                value = getattr(table[req["obj"]], req["name"])
            elif op == "setattr":
                setattr(table[req["obj"]], req["name"], dec(req["value"]))
                value = None
            elif op == "call":
                value = table[req["obj"]](*[dec(a) for a in req["args"]],
                                          **{k: dec(a) for k, a in req["kwargs"].items()})
            elif op == "op":
                value = OPS[req["name"]](table[req["obj"]], *[dec(a) for a in req["args"]])
            elif op == "iter":
                value = list(table[req["obj"]])
            elif op == "isinstance":
                value = isinstance(table[req["obj"]], table[req["cls"]])
            else:
                raise ValueError(f"unknown op {op}")
            resp = {"ok": True, "value": enc(value)}
        except BaseException as e:  # noqa: BLE001 - every failure goes back as data
            if isinstance(e, (KeyboardInterrupt,)):
                raise
            cls = type(e)
            resp = {"ok": False, "exc": {"cls": enc_other(cls), "module": cls.__module__,
                                         "name": cls.__name__, "msg": str(e)[:2000]}}
        try:
            data = json.dumps(resp)
        except (TypeError, ValueError) as e:  # e.g. a str subclass that can't encode
            data = json.dumps({"ok": False, "exc": {"cls": None, "module": "builtins", "name": "TypeError",
                                                    "msg": f"result can't cross the process boundary: {e}"}})
        proto_out.write(data + "\n")
        proto_out.flush()


# ---------------------------------------------------------------------------------------
# Trusted side: the pytest plugin.
# ---------------------------------------------------------------------------------------

class IsolationError(RuntimeError):
    pass


class _Host:
    """The host process, started lazily and restarted if the agent's code killed it."""

    CALL_TIMEOUT_S = 60

    def __init__(self, folder: str, script: str):
        self.folder, self.script = folder, script
        self.proc = None
        self.job = None
        self.generation = 0
        self._classes: dict[tuple[int, int], type] = {}

    def _start(self):
        import queue
        import subprocess
        import threading
        argv = [sys.executable, "-I", self.script, self.folder]
        pipes = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ),
                     cwd=self.folder)
        if os.name == "nt":
            # Its own (nested) job, assigned while suspended: everything the agent's code
            # starts can be killed together, before pytest writes its results.
            import ctypes
            from vsm_winjob import Job
            self.job = Job()
            self.proc = subprocess.Popen(argv, creationflags=0x00000004, **pipes)  # CREATE_SUSPENDED
            try:
                self.job.assign(self.proc.pid)
            finally:
                ctypes.WinDLL("ntdll").NtResumeProcess(int(self.proc._handle))
        else:
            self.proc = subprocess.Popen(argv, start_new_session=True, **pipes)
        self.generation += 1
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(ln) for ln in self.proc.stdout] + [self.lines.put(None)],
                         daemon=True).start()
        threading.Thread(target=lambda: [sys.stderr.buffer.write(b) for b in self.proc.stderr], daemon=True).start()

    def request(self, **req):
        import queue
        if self.proc is None or self.proc.poll() is not None:
            self._start()
        self.proc.stdin.write((json.dumps(req) + "\n").encode())
        self.proc.stdin.flush()
        try:
            line = self.lines.get(timeout=self.CALL_TIMEOUT_S)
        except queue.Empty:
            self.proc.kill()
            raise IsolationError(f"the code under test did not answer within {self.CALL_TIMEOUT_S}s")
        if line is None:
            raise IsolationError("the code under test exited")
        resp = json.loads(line)
        if resp["ok"]:
            return self.dec(resp["value"])
        raise self.exception(resp["exc"])

    # -- decoding ------------------------------------------------------------------------
    def dec(self, v):
        return _dec_value(v, self._dec_handle)

    def _dec_handle(self, o):
        if "$h" not in o:
            raise IsolationError(f"bad reply {o!r}")
        kind, key = o["kind"], (self.generation, o["$h"])
        if kind == "module":
            return _RemoteModule(self, o["$h"], o["type"])
        if kind in ("class", "exc_class"):
            if key not in self._classes:
                self._classes[key] = self._make_class(o)
            return self._classes[key]
        return _RemoteObject(self, o["$h"], o.get("type", "?"), self.dec(o["plain"]) if "plain" in o else _NO)

    def _make_class(self, o):
        name = o["type"].rsplit(".", 1)[-1]
        if o["kind"] == "exc_class":
            base = next((getattr(builtins, b) for b in o.get("bases", []) if isinstance(getattr(builtins, b, None), type)
                         and issubclass(getattr(builtins, b), BaseException)), Exception)
            return _RemoteExcMeta(name, (base,), {"_vsm_hid": o["$h"], "_vsm_host": self})
        return _RemoteClassMeta(name, (), {"_vsm_hid": o["$h"], "_vsm_host": self})

    def exception(self, e) -> BaseException:
        std = sys.modules.get(e.get("module") or "") if (e.get("module") or "").split(".")[0] in \
            sys.stdlib_module_names else None
        if e.get("module") == "builtins" and isinstance(getattr(builtins, e["name"], None), type):
            cls = getattr(builtins, e["name"])
        elif std is not None and isinstance(getattr(std, e["name"], None), type):
            cls = getattr(std, e["name"])  # e.g. decimal.InvalidOperation: the real class
        elif e.get("cls"):
            cls = self._dec_handle(e["cls"])
            if not (isinstance(cls, type) and issubclass(cls, BaseException)):
                cls = Exception
        else:
            cls = Exception
        if not issubclass(cls, Exception):  # SystemExit/KeyboardInterrupt from agent code: just an error here
            cls = IsolationError
        try:
            return cls(e["msg"])
        except Exception:  # noqa: BLE001
            return IsolationError(f"{e['name']}: {e['msg']}")

    # -- encoding arguments ----------------------------------------------------------------
    def enc(self, x):
        def other(o):
            if isinstance(o, _RemoteObject):
                return {"$ref": object.__getattribute__(o, "_hid")}
            if isinstance(o, _RemoteModule):
                return {"$ref": o._vsm_hid}
            if isinstance(o, type) and "_vsm_hid" in o.__dict__:
                return {"$ref": o.__dict__["_vsm_hid"]}
            raise TypeError(f"can't pass {type(o).__name__} to isolated code (only plain data and its own objects)")
        return _enc_value(x, other)


_NO = object()


class _RemoteObject:
    __slots__ = ("_host", "_hid", "_type", "_plain")

    def __init__(self, host, hid, type_, plain):
        object.__setattr__(self, "_host", host)
        object.__setattr__(self, "_hid", hid)
        object.__setattr__(self, "_type", type_)
        object.__setattr__(self, "_plain", plain)

    def _req(self, **kw):
        return object.__getattribute__(self, "_host").request(obj=object.__getattribute__(self, "_hid"), **kw)

    def __getattr__(self, name):
        return self._req(op="getattr", name=name)

    def __setattr__(self, name, value):
        self._req(op="setattr", name=name, value=object.__getattribute__(self, "_host").enc(value))

    def __call__(self, *args, **kwargs):
        host = object.__getattribute__(self, "_host")
        return self._req(op="call", args=[host.enc(a) for a in args],
                         kwargs={k: host.enc(v) for k, v in kwargs.items()})

    def __iter__(self):
        return iter(self._req(op="iter"))


def _make_op(name):
    def method(self, *args):
        plain = object.__getattribute__(self, "_plain")
        if name in ("__eq__", "__ne__") and plain is not _NO and args and not isinstance(args[0], _RemoteObject):
            return (plain == args[0]) if name == "__eq__" else (plain != args[0])
        host = object.__getattribute__(self, "_host")
        return self._req(op="op", name=name, args=[host.enc(a) for a in args])
    method.__name__ = name
    return method


for _name in OPS:
    setattr(_RemoteObject, _name, _make_op(_name))


class _RemoteClassMeta(type):
    """A local stand-in for a class defined by the agent's code."""

    def __call__(cls, *args, **kwargs):
        host = cls.__dict__["_vsm_host"]
        return host.request(op="call", obj=cls.__dict__["_vsm_hid"], args=[host.enc(a) for a in args],
                            kwargs={k: host.enc(v) for k, v in kwargs.items()})

    def __getattr__(cls, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return cls.__dict__["_vsm_host"].request(op="getattr", obj=cls.__dict__["_vsm_hid"], name=name)

    def __instancecheck__(cls, inst):
        if not isinstance(inst, _RemoteObject):
            return False
        return cls.__dict__["_vsm_host"].request(op="isinstance", obj=object.__getattribute__(inst, "_hid"),
                                                 cls=cls.__dict__["_vsm_hid"])


class _RemoteExcMeta(type):
    """Stand-in for an exception class from the agent's code: a real local exception subclass
    (of the right builtin base), so pytest.raises works on both sides."""


class _RemoteModule(type(sys)):
    def __init__(self, host, hid, name):
        super().__init__(name)
        self.__dict__["_vsm_host"] = host
        self.__dict__["_vsm_hid"] = hid
        self.__path__ = []  # lets `import pkg.sub` go through the hook as well

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return self.__dict__["_vsm_host"].request(op="getattr", obj=self.__dict__["_vsm_hid"], name=name)


class _Finder:
    """Import hook: modules from the agent's folder are served as proxies, nothing else."""

    def __init__(self, host: _Host, names: set[str]):
        self.host, self.names = host, names

    def find_spec(self, fullname, path=None, target=None):
        import importlib.machinery
        if fullname.split(".")[0] not in self.names:
            return None
        return importlib.machinery.ModuleSpec(fullname, self, is_package=True)

    def create_module(self, spec):
        mod = self.host.request(op="import", module=spec.name)
        if not isinstance(mod, _RemoteModule):
            raise ImportError(spec.name)
        mod.__spec__, mod.__loader__ = spec, self
        return mod

    def exec_module(self, module):
        pass


def agent_module_names(folder: str, skip: set[str]) -> set[str]:
    """Top-level names the agent's folder provides, minus anything the trusted side can already
    import (stdlib, pytest...): the agent can't shadow those, here or anywhere."""
    import importlib.machinery
    names = set()
    for entry in os.listdir(folder):
        p = os.path.join(folder, entry)
        name = entry[:-3] if entry.endswith(".py") else entry if os.path.isdir(p) else None
        if not name or not name.isidentifier() or name in skip:
            continue
        if name in sys.stdlib_module_names or importlib.machinery.PathFinder.find_spec(name) is not None:
            continue
        names.add(name)
    return names


def pytest_configure(config):
    folder = os.environ.get("VSM_ISOLATE_FOLDER")
    if not folder:
        return
    skip = set(filter(None, os.environ.get("VSM_ISOLATE_SKIP", "").split(",")))
    host = _Host(folder, os.path.abspath(__file__))
    sys.meta_path.insert(0, _Finder(host, agent_module_names(folder, skip)))
    config._vsm_host = host


def _kill_host(config) -> None:
    host = getattr(config, "_vsm_host", None)
    if not host or not host.proc:
        return
    if os.name == "nt" and getattr(host, "job", None):
        host.job.terminate(1)  # the host and anything it started
    elif os.name != "nt":
        import signal
        try:
            os.killpg(host.proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if host.proc.poll() is None:
        host.proc.kill()


def pytest_sessionfinish(session, exitstatus):
    # Before the junit report is written (this hook runs first, see tryfirst below):
    # nothing from the agent's code may still be running when results hit the disk.
    _kill_host(session.config)


pytest_sessionfinish.tryfirst = True


def pytest_unconfigure(config):
    _kill_host(config)


if __name__ == "__main__":
    host_main(sys.argv[1])
