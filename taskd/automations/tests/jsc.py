"""Run JavaScript for the tests (the real dashboard code: camctl.js, wake.js, sky.js), with Node if it's installed, else
in-process via the system JavaScriptCore library (ctypes)."""
import ctypes, glob, json, shutil, subprocess

NODE = shutil.which("node")
_RUNNER = """const vm=require("vm"),ctx=vm.createContext({});require("readline").createInterface({input:process.stdin}).on("line",l=>{
let r;try{r={v:String(vm.runInContext(JSON.parse(l),ctx))}}catch(e){r={e:String(e)}}process.stdout.write(JSON.stringify(r)+"\\n")})"""


class NodeJS:
    def __init__(self):
        self.p = subprocess.Popen([NODE, "-e", _RUNNER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    def eval(self, code):
        self.p.stdin.write(json.dumps(code) + "\n"); self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        if "e" in r: raise RuntimeError("JS error: " + r["e"])
        return r["v"]


_libs = sorted(glob.glob("/usr/lib/*/libjavascriptcoregtk-4.1.so*"))
if not NODE and not _libs: raise SystemExit("these tests need Node.js (or libjavascriptcoregtk-4.1)")
if NODE: lib = None
else: lib = ctypes.CDLL(_libs[0])
P = ctypes.c_void_p
if lib:
    lib.JSGlobalContextCreate.restype = P; lib.JSGlobalContextCreate.argtypes = [P]
    lib.JSStringCreateWithUTF8CString.restype = P; lib.JSStringCreateWithUTF8CString.argtypes = [ctypes.c_char_p]
    lib.JSEvaluateScript.restype = P; lib.JSEvaluateScript.argtypes = [P, P, P, P, ctypes.c_int, ctypes.POINTER(P)]
    lib.JSValueToStringCopy.restype = P; lib.JSValueToStringCopy.argtypes = [P, P, ctypes.POINTER(P)]
    lib.JSStringGetMaximumUTF8CStringSize.restype = ctypes.c_size_t; lib.JSStringGetMaximumUTF8CStringSize.argtypes = [P]
    lib.JSStringGetUTF8CString.restype = ctypes.c_size_t; lib.JSStringGetUTF8CString.argtypes = [P, ctypes.c_char_p, ctypes.c_size_t]
    lib.JSStringRelease.argtypes = [P]


class _JSC:
    def __init__(self): self.ctx = lib.JSGlobalContextCreate(None)
    def _str(self, v):
        exc = P(); s = lib.JSValueToStringCopy(self.ctx, v, ctypes.byref(exc))
        n = lib.JSStringGetMaximumUTF8CStringSize(s); buf = ctypes.create_string_buffer(n)
        lib.JSStringGetUTF8CString(s, buf, n); lib.JSStringRelease(s); return buf.value.decode()
    def eval(self, code):
        src = lib.JSStringCreateWithUTF8CString(code.encode()); exc = P()
        v = lib.JSEvaluateScript(self.ctx, src, None, None, 1, ctypes.byref(exc)); lib.JSStringRelease(src)
        if exc.value: raise RuntimeError("JS error: " + self._str(exc))
        return self._str(v)


JS = NodeJS if NODE else _JSC
