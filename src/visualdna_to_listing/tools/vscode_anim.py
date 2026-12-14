"""
VSCode 任务栏动画提示

在 VSCode 集成终端中运行脚本时，让任务栏图标显示进行中动画和当前任务序号角标；
任务结束后恢复任务栏原状。
"""

import ctypes
import os
import sys
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# VSCode 任务栏提示：在 VSCode 中运行时让任务栏图标显示进行中动画，任务结束后恢复
# ---------------------------------------------------------------------------

# 注意：Windows 不会闪烁“前台窗口”的任务栏按钮（FlashWindowEx 返回成功但无动画），
# 而从 VSCode 集成终端启动时 VSCode 几乎总是前台窗口，所以闪烁方案实际不可见。
# 因此在 ITaskbarList3 上设置不确定进度（图标上的滚动进度条），前台时同样可见。

_FLASHW_STOP = 0x00000000        # 停止闪烁，恢复任务栏原始状态
_FLASHW_CAPTION = 0x00000001     # 闪烁标题栏
_FLASHW_TRAY = 0x00000002        # 闪烁任务栏图标
_FLASHW_ALL = _FLASHW_CAPTION | _FLASHW_TRAY
_FLASHW_TIMERNOFG = 0x0000000C   # 窗口不在前台时持续闪烁

# ITaskbarList3：任务栏进度状态（VSCode 在前台时同样显示滚动动画）
_CLSCTX_INPROC_SERVER = 0x1
_VTBL_RELEASE = 2
_VTBL_HRINIT = 3
_VTBL_SETPROGRESS_STATE = 10
_VTBL_SETOVERLAY_ICON = 18
_TBPF_NOPROGRESS = 0
_TBPF_INDETERMINATE = 1
_SM_CXSMICON = 49


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


_CLSID_TaskbarList = _GUID(
    0x56FDF344, 0xFD6D, 0x11D0,
    (ctypes.c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
)
_IID_ITaskbarList3 = _GUID(
    0xEA1AFB91, 0x9E28, 0x4B86,
    (ctypes.c_ubyte * 8)(0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF),
)

_VSCODE_PROCESS_NAMES = ("code.exe", "code - insiders.exe", "cursor.exe")


def is_running_in_vscode() -> bool:
    """判断当前脚本是否运行在 VSCode 的集成终端中。

    仅凭环境变量不够可靠（可能从其他终端继承到过期的 VSCODE_PID），
    因此设置环境变量时还要求进程祖先链中确实存在 VSCode 进程。
    """
    if os.environ.get("TERM_PROGRAM", "").lower() in ("vscode", "cursor"):
        return True
    if not any(os.environ.get(key) for key in ("VSCODE_PID", "VSCODE_IPC_HOOK_CLI")):
        return False
    return bool(_vscode_process_ids())


def _snapshot_processes() -> Dict[int, Tuple[int, str]]:
    """
    获取进程快照

    Returns:
        {pid: (父进程 pid, 可执行文件名)}，获取失败时返回空字典
    """
    if sys.platform != "win32":
        return {}

    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    processes: Dict[int, Tuple[int, str]] = {}
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return {}

    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            processes[int(entry.th32ProcessID)] = (
                int(entry.th32ParentProcessID),
                entry.szExeFile,
            )
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    return processes


def _vscode_process_ids() -> List[int]:
    """找出可能的 VSCode 窗口进程 pid（环境变量 VSCODE_PID + 进程祖先链）。"""
    processes = _snapshot_processes()
    candidates: List[int] = []

    pid_env = os.environ.get("VSCODE_PID", "").strip()
    if pid_env.isdigit():
        candidate = int(pid_env)
        name = processes.get(candidate, (0, ""))[1].lower()
        if not processes or name in _VSCODE_PROCESS_NAMES:
            candidates.append(candidate)

    pid = os.getpid()
    seen = set()
    while pid and pid not in seen:
        seen.add(pid)
        parent, name = processes.get(pid, (0, ""))
        if name.lower() in _VSCODE_PROCESS_NAMES and pid not in candidates:
            candidates.append(pid)
        pid = parent

    return candidates


def _find_vscode_window() -> Optional[int]:
    """
    查找 VSCode 主窗口的句柄（HWND）

    Returns:
        窗口句柄，未找到时返回 None
    """
    if sys.platform != "win32":
        return None

    process_ids = _vscode_process_ids()
    if not process_ids:
        return None

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]

    enum_window_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found: List[int] = []

    def _on_window(hwnd, _lparam):
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in process_ids and user32.IsWindowVisible(hwnd):
            if user32.GetWindowTextLengthW(hwnd) > 0:
                found.append(hwnd)
                return False  # 找到主窗口，停止枚举
        return True

    callback = enum_window_proc(_on_window)
    user32.EnumWindows(callback, 0)
    return found[0] if found else None


def _flash_window(hwnd: int, flags: int, count: int = 0, timeout_ms: int = 0) -> bool:
    """调用 FlashWindowEx，让指定窗口的任务栏按钮闪烁或停止闪烁。"""
    if sys.platform != "win32":
        return False

    import ctypes
    from ctypes import wintypes

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("hwnd", wintypes.HWND),
            ("dwFlags", wintypes.DWORD),
            ("uCount", wintypes.UINT),
            ("dwTimeout", wintypes.DWORD),
        ]

    info = FLASHWINFO(
        cbSize=ctypes.sizeof(FLASHWINFO),
        hwnd=hwnd,
        dwFlags=flags,
        uCount=count,
        dwTimeout=timeout_ms,
    )
    try:
        return bool(ctypes.windll.user32.FlashWindowEx(ctypes.byref(info)))
    except Exception:
        return False


def _com_call(instance: ctypes.c_void_p, index: int, restype, argtypes, args):
    """按 vtable 索引调用 COM 接口方法。"""
    vtable = ctypes.cast(instance, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    func = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])
    return func(instance, *args)


def _create_taskbar_list() -> Optional[ctypes.c_void_p]:
    """创建并初始化 ITaskbarList3 实例，失败返回 None。"""
    if sys.platform != "win32":
        return None

    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        instance = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_TaskbarList),
            None,
            _CLSCTX_INPROC_SERVER,
            ctypes.byref(_IID_ITaskbarList3),
            ctypes.byref(instance),
        )
        if hr != 0 or not instance.value:
            return None
        if _com_call(instance, _VTBL_HRINIT, ctypes.c_long, [], []) != 0:
            _com_release(instance)
            return None
        return instance
    except Exception:
        return None


def _com_release(instance: ctypes.c_void_p) -> None:
    """释放 COM 接口引用。"""
    try:
        _com_call(instance, _VTBL_RELEASE, ctypes.c_ulong, [], [])
    except Exception:
        pass


def _set_taskbar_progress(instance: ctypes.c_void_p, hwnd: int, state: int) -> bool:
    """设置任务栏进度状态：_TBPF_INDETERMINATE 显示滚动动画，_TBPF_NOPROGRESS 清除。"""
    from ctypes import wintypes

    try:
        hr = _com_call(
            instance,
            _VTBL_SETPROGRESS_STATE,
            ctypes.c_long,
            [wintypes.HWND, ctypes.c_int],
            [hwnd, state],
        )
    except Exception:
        return False
    return hr == 0


def _set_overlay_icon(
    instance: ctypes.c_void_p, hwnd: int, hicon: Optional[int], description: Optional[str]
) -> bool:
    """设置任务栏按钮角标；hicon 传 0 / None 时清除。"""
    from ctypes import wintypes

    try:
        hr = _com_call(
            instance,
            _VTBL_SETOVERLAY_ICON,
            ctypes.c_long,
            [wintypes.HWND, wintypes.HICON, wintypes.LPCWSTR],
            [hwnd, hicon or 0, description],
        )
    except Exception:
        return False
    return hr == 0


def _rgba_to_hicon(img) -> Optional[int]:
    """把 RGBA 图像转换为 HICON（32 位带 alpha 的 DIB），失败返回 None。"""
    if sys.platform != "win32":
        return None

    from ctypes import wintypes

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    class ICONINFO(ctypes.Structure):
        _fields_ = [
            ("fIcon", wintypes.BOOL),
            ("xHotspot", wintypes.DWORD),
            ("yHotspot", wintypes.DWORD),
            ("hbmMask", wintypes.HBITMAP),
            ("hbmColor", wintypes.HBITMAP),
        ]

    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32

    width, height = img.size
    data = img.tobytes("raw", "BGRA")

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # 负数表示自上而下的 DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0  # BI_RGB

    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateBitmap.restype = wintypes.HBITMAP
    gdi32.CreateBitmap.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
    ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.CreateIconIndirect.restype = wintypes.HICON
    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]

    hdc = gdi32.CreateCompatibleDC(None)
    if not hdc:
        return None

    bits = ctypes.c_void_p()
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    if not hbm_color or not bits:
        gdi32.DeleteDC(hdc)
        return None

    ctypes.memmove(bits, data, len(data))
    hbm_mask = gdi32.CreateBitmap(width, height, 1, 1, None)

    icon_info = ICONINFO(True, 0, 0, hbm_mask, hbm_color)
    hicon = user32.CreateIconIndirect(ctypes.byref(icon_info))

    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    gdi32.DeleteDC(hdc)
    return hicon or None


def _destroy_icon(hicon: Optional[int]) -> None:
    """销毁 HICON，避免句柄泄漏。"""
    if sys.platform != "win32" or not hicon:
        return
    try:
        user32 = ctypes.windll.user32
        user32.DestroyIcon.argtypes = [ctypes.c_void_p]
        user32.DestroyIcon.restype = ctypes.c_int
        user32.DestroyIcon(hicon)
    except Exception:
        pass


def _create_number_icon(text: str, size: int) -> Optional[int]:
    """绘制「蓝底白字」的圆形数字角标并转换为 HICON。"""
    if sys.platform != "win32":
        return None

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, size - 1, size - 1), fill=(0, 120, 212, 255))

    # 从大到小挑选能放进圆形内的字号
    font = None
    font_size = size - 2
    while font_size >= 6:
        try:
            candidate = ImageFont.truetype("segoeuib.ttf", font_size)
        except OSError:
            font = ImageFont.load_default()
            break
        bbox = draw.textbbox((0, 0), text, font=candidate)
        if bbox[2] - bbox[0] <= size - 3:
            font = candidate
            break
        font_size -= 1
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), text, font=font)
    x = (size - (bbox[2] - bbox[0])) / 2 - bbox[0]
    y = (size - (bbox[3] - bbox[1])) / 2 - bbox[1]
    draw.text((x, y), text, font=font, fill=(255, 255, 255, 255))

    return _rgba_to_hicon(img)


class _VSCodeTaskbarIndicator:
    """在 VSCode 中运行期间让任务栏图标显示进行中动画，任务结束后恢复正常。"""

    def __init__(self) -> None:
        self._hwnd: Optional[int] = None
        self._taskbar: Optional[ctypes.c_void_p] = None
        self._hicon: Optional[int] = None
        self._flashing = False
        self._active = False

    def start(self) -> bool:
        """开始提示；不在 VSCode 中或未找到窗口时静默跳过。"""
        if self._active or not is_running_in_vscode():
            return False

        hwnd = _find_vscode_window()
        if not hwnd:
            return False

        taskbar = _create_taskbar_list()
        if taskbar is not None and _set_taskbar_progress(taskbar, hwnd, _TBPF_INDETERMINATE):
            self._taskbar = taskbar
            print("检测到在 VSCode 中运行，任务栏图标显示进行中动画（任务结束后恢复）")
        else:
            if taskbar is not None:
                _com_release(taskbar)
            # 回退到闪烁：仅当窗口不在前台时 Windows 才会显示
            if not _flash_window(hwnd, _FLASHW_ALL | _FLASHW_TIMERNOFG):
                return False
            self._flashing = True
            print("检测到在 VSCode 中运行，已设置任务栏闪烁提示（切到其他窗口时可见）")

        self._hwnd = hwnd
        self._active = True
        return True

    def update(self, current: int, total: int, label: str = "") -> None:
        """在任务栏图标上显示当前任务序号（如 3/10 中的 3）。"""
        if not self._active or self._taskbar is None or not self._hwnd:
            return

        icon_size = ctypes.windll.user32.GetSystemMetrics(_SM_CXSMICON) or 16
        hicon = _create_number_icon(str(current), icon_size)
        if not hicon:
            return

        description = f"处理中 {current}/{total}"
        if label:
            description += f"：{label}"
        if not _set_overlay_icon(self._taskbar, self._hwnd, hicon, description):
            _destroy_icon(hicon)
            return

        _destroy_icon(self._hicon)
        self._hicon = hicon

    def stop(self) -> None:
        """停止提示，恢复任务栏原状。"""
        if not self._active or not self._hwnd:
            return

        if self._taskbar is not None:
            _set_overlay_icon(self._taskbar, self._hwnd, None, None)
            _set_taskbar_progress(self._taskbar, self._hwnd, _TBPF_NOPROGRESS)
            _com_release(self._taskbar)
            self._taskbar = None
        _destroy_icon(self._hicon)
        self._hicon = None
        if self._flashing:
            _flash_window(self._hwnd, _FLASHW_STOP)
            self._flashing = False

        self._active = False
        self._hwnd = None
        print("任务结束，已恢复 VSCode 任务栏状态")
