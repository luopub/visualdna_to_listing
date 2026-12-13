import time
from PyTaskbar import TaskbarProgress, ProgressType
import win32gui  # 需要 pip install pywin32

# 1. 自动查找 VS Code 窗口句柄
def find_vscode_hwnd():
    hwnds = []
    def callback(hwnd, hwnds):
        if win32gui.IsWindowVisible(hwnd) and "Visual Studio Code" in win32gui.GetWindowText(hwnd):
            hwnds.append(hwnd)
        return True
    win32gui.EnumWindows(callback, hwnds)
    if not hwnds:
        raise Exception("未找到 VS Code 窗口，请确保其处于打开状态。")
    return hwnds[0]

# 2. 初始化并控制进度
vscode_hwnd = find_vscode_hwnd()
progress = TaskbarProgress(vscode_hwnd)  # 传入窗口句柄

# 显示“不确定进度”（滚动/脉冲效果）
progress.set_progress_type(ProgressType.INDETERMINATE)
print("VS Code 任务栏图标正在滚动...")
time.sleep(5)  # 持续 5 秒

# 切换为正常进度条并更新
progress.set_progress_type(ProgressType.NORMAL)
for i in range(100):
    progress.set_progress(i)
    time.sleep(0.05)

# 完成后闪烁提示
progress.flash_done()