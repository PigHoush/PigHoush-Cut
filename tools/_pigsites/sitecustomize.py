r"""回归跑批的收尾兜底（只在跑用例时随 PYTHONPATH 进入，正常运行不加载）。

问题：`os._exit()` 在 Windows 上最终走 ExitProcess，会逐个 DLL 跑
DLL_PROCESS_DETACH。进程里同时挂着 libmpv / Qt / 音频栈时，卸载偶尔互相
等待，表现为「用例断言全过、结果行也打出来了，进程却永远不退」，
每份吃掉跑批 300s 超时（v0.8.37 第三轮 4 份、合计约 20 分钟）。

做法：把 os._exit 换成 kernel32!TerminateProcess —— 直接终止进程，跳过
DLL_PROCESS_DETACH。语义不变：立刻退出、返回码照给、不跑 atexit。

用法：runner 里设
  $env:PIGCUT_FAST_EXIT = "1"
  $env:PYTHONPATH = "$Root;$Root\tools\_pigsites"
"""
import ctypes
import os
import sys

if os.environ.get("PIGCUT_FAST_EXIT") == "1" and sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.GetCurrentProcess.restype = ctypes.c_void_p
    _k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _k32.TerminateProcess.restype = ctypes.c_int
    _real_exit = os._exit

    def _exit_fast(code=0):
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        try:
            _k32.TerminateProcess(_k32.GetCurrentProcess(), int(code))
        except Exception:
            pass
        _real_exit(code)          # 兜底：TerminateProcess 被判失败时不至于活着

    os._exit = _exit_fast