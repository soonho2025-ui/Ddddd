"""Function-level observation of Lua code run by the legacy package through ctypes + liblua5.4.

Installed from sitecustomize when PM214_LUAHOOK_DIR is set. ctypes.CDLL is replaced by a subclass that, for the
Lua 5.4 library only, wraps the chunk loaders (luaL_loadbufferx, luaL_loadstring, luaL_loadbuffer): after a chunk
is loaded into a lua_State, a Lua call hook (debug.sethook, 'c') is installed once in that state. The hook writes,
the first time a Lua function is entered, its chunk id, linedefined, lastlinedefined and the type of the global
`reaper` at that moment (nil = standalone Lua; table = a simulated host supplied by the package's own test).
Loaded chunk texts are saved so functions can be mapped back to the original .lua files. Observation only: the
hook reads debug.getinfo and writes files, it does not change values the scripts see."""
import ctypes
import hashlib
import itertools
import os

_DIR = os.environ.get("PM214_LUAHOOK_DIR")
_REAL = ctypes.CDLL
_SID = itertools.count(1)

HOOK = r'''
local R = debug.getregistry()
if R.__pm214_hook then return end
R.__pm214_hook = true
local open, getinfo, rawget, type, G = io.open, debug.getinfo, rawget, type, R[2]
local dir, sid = __DIR__, __SID__
local ids, seen, nid = {}, {}, 0
debug.sethook(function()
  local i = getinfo(2, 'S')
  if not i or i.what ~= 'Lua' then return end
  local src = i.source
  local id = ids[src]
  if not id then
    nid = nid + 1
    id = sid .. '_' .. nid
    ids[src] = id
    local f = open(dir .. '/src_' .. id .. '.txt', 'wb')
    if f then f:write(src) f:close() end
  end
  local rp = type(rawget(G, 'reaper'))
  local k = id .. ':' .. i.linedefined .. ':' .. rp
  if seen[k] then return end
  seen[k] = true
  local f = open(dir .. '/calls.tsv', 'ab')
  if f then f:write(id, '\t', i.linedefined, '\t', i.lastlinedefined, '\t', rp, '\n') f:close() end
end, 'c')
'''


class _Wrap:
    def __init__(self, lib, real, kind):
        self._lib, self._real, self._kind = lib, real, kind

    def __setattr__(self, k, v):
        if k in ("argtypes", "restype", "errcheck"):
            setattr(self._real, k, v)
        else:
            object.__setattr__(self, k, v)

    def __getattr__(self, k):
        return getattr(self._real, k)

    def __call__(self, *a):
        r = self._real(*a)
        try:
            state = a[0]
            state = state.value if hasattr(state, "value") else state
            if self._kind == "bufferx" and len(a) >= 4:
                buf, n, name = a[1], a[2], a[3]
                data = ctypes.string_at(buf, n) if isinstance(buf, int) else bytes(buf)[:n]
                _save(name if isinstance(name, bytes) else (name or b"").encode() if isinstance(name, str) else b"", data)
            elif self._kind == "string" and len(a) >= 2:
                s = a[1] if isinstance(a[1], bytes) else str(a[1]).encode()
                _save(s, s)
            if r == 0 and state:
                _install(self._lib, state)          # once per state: the Lua side checks a registry flag
        except Exception as e:      # observation must never break the observed code
            _log("hook error: %r" % (e,))
        return r


def _log(s):
    with open(os.path.join(_DIR, "hook.log"), "a") as fh:
        fh.write(s + "\n")


def _save(chunkname, data):
    """Every distinct (chunk name, text) pair; bufs.tsv maps the chunk name's hash to the saved texts."""
    hn = hashlib.sha256(chunkname).hexdigest()[:24]
    hd = hashlib.sha256(data).hexdigest()[:24]
    p = os.path.join(_DIR, "buf_%s.bin" % hd)
    if not os.path.exists(p):
        with open(p, "wb") as fh:
            fh.write(data)
    with open(os.path.join(_DIR, "bufs.tsv"), "a") as fh:
        fh.write("%s\t%s\n" % (hn, hd))


def _install(lib, state):
    raw = _REAL(lib._name)
    load = raw.luaL_loadstring
    load.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    load.restype = ctypes.c_int
    call = raw.lua_pcallk
    call.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ssize_t, ctypes.c_void_p]
    call.restype = ctypes.c_int
    sid = "%d_%d" % (os.getpid(), next(_SID))
    q = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    code = HOOK.replace("__DIR__", q(_DIR)).replace("__SID__", q(sid)).encode()
    if load(state, code) == 0:
        rc = call(state, 0, 0, 0, 0, None)
        if rc != 0:
            # the error message is on the stack: pop it (lua_settop(L, -2))
            st = raw.lua_settop
            st.argtypes = [ctypes.c_void_p, ctypes.c_int]
            st(state, -2)
            _log("install failed rc=%d" % rc)
    else:
        _log("hook compile failed")


class CDLL(_REAL):
    """ctypes.CDLL.__getattr__ resolves through __getitem__ and caches the function on the instance; the loaders of
    the Lua 5.4 library are replaced by wrappers at that point (other libraries and symbols are untouched)."""
    def __getitem__(self, name):
        f = _REAL.__getitem__(self, name)
        if isinstance(name, str) and "lua5.4" in str(self._name) and \
                name in ("luaL_loadbufferx", "luaL_loadstring", "luaL_loadbuffer"):
            return _Wrap(self, f, "string" if name == "luaL_loadstring" else "bufferx")
        return f


def install():
    if _DIR:
        os.makedirs(_DIR, exist_ok=True)
        ctypes.CDLL = CDLL
