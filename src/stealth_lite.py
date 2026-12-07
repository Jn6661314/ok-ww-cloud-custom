"""低侵入「减特征」层（opt-in，默认关闭）。

参考 OKWW-GB / stealthfw 的思路，但**只做不影响功能、不碰投屏窗口、
不做内存/内核/PEB 隐藏**的几项。目标只是减少本地日志与上报里可被简单
归类的固定特征，不能、也不承诺防止封号。真正决定是否封号的是服务端
的行为统计（固定路线、毫秒级反应、长时间运行），客户端无法改变。

开关：``%APPDATA%/ok-ww-custom/stealth_lite.json``，``{"enable": true}`` 才启用。
另有 ``only_pc_exe``（默认 true）：仅当运行在**本地 PC 游戏客户端 exe** 时启用；
云游戏、手机投屏（内置引擎/桌面端）、远控串流窗口一律跳过——这些场景没有本地
ACE 可规避，减特征没有意义，也不该干扰投屏窗口匹配与输入节奏。
关闭时本模块完全不改动任何东西；开启时做四件事：

1. 日志脱敏：在 ``logging.LogRecord.getMessage`` 层把产品名、安装路径、
   用户目录替换成占位符（对文件日志和界面日志同时生效，不影响日志级别）。
2. 关闭遥测/统计上报：把全局 config 的 ``analytics`` 段置空，使 ok 启动
   时不创建 Analytics 实例（手动更新/手动检查仍可用）。
3. 输入节奏抖动：给 interaction 的 send_key / click 加 1~16 ms 随机延迟，
   打破毫秒级完全一致的点击间隔。只作用于真实输入调用，不影响任务逻辑。
4. 句柄权限收敛工具：提供 ``query_process_name(pid)``，用
   ``PROCESS_QUERY_LIMITED_INFORMATION`` 而非 ``PROCESS_VM_READ`` 读取进程名，
   供需要判断 ACE 进程是否存在时使用；本模块不主动扫描。

所有 hook 都幂等，重复 install 不会叠加；``uninstall()`` 可完整还原。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import os
import random
import sys
import threading
import time

# 单进程内全局状态，避免多次 install 叠加 patch
_state = {
    'enabled': False,
    'original_get_message': None,
    'patched_classes': [],
    'lock': threading.RLock(),
}

# 日志里要替换的产品/路径特征（长串在前，避免短的先命中）
_REPLACEMENTS = [
    ('ok-wuthering-waves', '<app>'),
    ('ok-ww-cloud-custom', '<app>'),
    ('ok-ww', '<app>'),
    ('Wuthering Waves', '<game>'),
    ('鸣潮', '<game>'),
]


def _user_home() -> str:
    try:
        return os.path.expanduser('~')
    except Exception:
        return ''


def sanitize_text(text: str) -> str:
    """把日志文本里的产品名与本机路径替换成占位符。纯字符串处理，可单测。"""
    if not isinstance(text, str):
        return text
    home = _user_home()
    if home:
        text = text.replace(home, '<home>')
        # Windows 上 expanduser 用反斜杠，日志里有时是正斜杠或转义形式
        text = text.replace(home.replace('\\', '/'), '<home>')
    localappdata = os.environ.get('LOCALAPPDATA', '')
    if localappdata:
        text = text.replace(localappdata, '<localappdata>')
        text = text.replace(localappdata.replace('\\', '/'), '<localappdata>')
    for needle, repl in _REPLACEMENTS:
        text = text.replace(needle, repl)
    return text


def _install_log_sanitizer() -> None:
    if _state['original_get_message'] is not None:
        return
    original = logging.LogRecord.getMessage

    def get_message(self):
        msg = original(self)
        try:
            return sanitize_text(msg)
        except Exception:
            return msg

    logging.LogRecord.getMessage = get_message
    _state['original_get_message'] = original


def disable_analytics(config) -> bool:
    """把 analytics 段置空以阻止遥测实例创建。返回是否改动了配置。"""
    if not isinstance(config, dict):
        return False
    value = config.get('analytics')
    if not value:
        return False
    config['analytics'] = None
    return True


def _install_input_jitter(interaction_classes) -> None:
    """给 interaction 类加 1~16ms 随机抖动；只 patch 一次。

    在类层面 patch，因而无论设备何时创建 interaction 实例都生效，
    不需要等到 start()。只 patch Windows 交互类（Pynput/PostMessage 等），
    手机投屏/ADB 的触点交互不在此列，避免改变投屏战斗节奏。
    """
    if _state['patched_classes'] or not interaction_classes:
        return
    patched = []
    for cls in interaction_classes:
        try:
            original_sk = cls.__dict__.get('send_key')
            original_click = cls.__dict__.get('click')
            if callable(original_sk):
                def make_sk(orig):
                    def jittered(self, *args, **kwargs):
                        time.sleep(random.uniform(0.001, 0.016))
                        return orig(self, *args, **kwargs)
                    return jittered
                setattr(cls, 'send_key', make_sk(original_sk))
                patched.append((cls, 'send_key', original_sk))
            if callable(original_click):
                def make_click(orig):
                    def jittered(self, *args, **kwargs):
                        time.sleep(random.uniform(0.001, 0.016))
                        return orig(self, *args, **kwargs)
                    return jittered
                setattr(cls, 'click', make_click(original_click))
                patched.append((cls, 'click', original_click))
        except Exception:
            continue
    if patched:
        _state['patched_classes'] = patched


# ---- 句柄权限收敛工具（不主动 hook） ------------------------------------
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_k32 = None
if sys.platform == 'win32':
    try:
        _k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        _k32.OpenProcess.restype = ctypes.c_void_p
        _k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        _k32.QueryFullProcessImageNameW.restype = wt.BOOL
        _k32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        _k32.CloseHandle.argtypes = [ctypes.c_void_p]
    except Exception:
        _k32 = None


def query_process_name(pid: int) -> str:
    """只读查询进程名：用 QUERY_LIMITED_INFORMATION，句柄即开即关。

    不读命令行、不读内存，避免对受保护游戏进程申请 PROCESS_VM_READ。
    非 Windows 或查询失败返回空串。
    """
    if _k32 is None or not pid:
        return ''
    handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ''
    try:
        size = wt.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = _k32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value) if ok else ''
    finally:
        _k32.CloseHandle(ctypes.c_void_p(handle))


def install(config=None, *, enabled: bool) -> bool:
    """按开关安装减特征层；返回是否真的启用了。线程安全、幂等。"""
    with _state['lock']:
        if not enabled:
            return False
        if _state['enabled']:
            return True
        _install_log_sanitizer()
        if config is not None:
            disable_analytics(config)
        _state['enabled'] = True
        return True


def install_input_jitter() -> None:
    """单独安装输入抖动（在 interaction 类可导入时调用）。幂等。"""
    with _state['lock']:
        if not _state['enabled'] or _state['patched_classes']:
            return
        classes = []
        try:
            from ok.device.interaction_methods.pynput import PynputInteraction
            classes.append(PynputInteraction)
        except Exception:
            pass
        try:
            from ok.device.interaction_methods.postmessage import PostMessageInteraction
            classes.append(PostMessageInteraction)
        except Exception:
            pass
        _install_input_jitter(classes)


def uninstall() -> None:
    """还原所有 patch（主要用于测试；正常运行不需要调用）。"""
    with _state['lock']:
        if _state['original_get_message'] is not None:
            logging.LogRecord.getMessage = _state['original_get_message']
            _state['original_get_message'] = None
        for cls, name, original in _state.get('patched_classes', []):
            try:
                setattr(cls, name, original)
            except Exception:
                pass
        _state['patched_classes'] = []
        _state['enabled'] = False


def is_enabled() -> bool:
    return _state['enabled']


def load_config() -> dict:
    """读取本地配置，默认 ``{"enable": False, "only_pc_exe": True}``。

    路径：``%APPDATA%/ok-ww-custom/stealth_lite.json``。
    不接进 UI 是有意的：这个实验层默认关闭、且不承诺防封，普通用户不该误开。
    读不到、坏 JSON、缺字段一律按默认，绝不抛异常影响启动。
    """
    result = {'enable': False, 'only_pc_exe': True}
    try:
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
        path = os.path.join(base, 'ok-ww-custom', 'stealth_lite.json')
        if not os.path.isfile(path):
            return result
        import json
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return result
        result['enable'] = bool(data.get('enable', False))
        result['only_pc_exe'] = bool(data.get('only_pc_exe', True))
    except Exception:
        pass
    return result


def load_enabled() -> bool:
    """兼容旧调用：只返回 enable。"""
    return load_config()['enable']


def is_local_pc_exe(device_manager) -> bool:
    """当前是否运行在**本地 PC 游戏客户端**（鸣潮 Windows exe）。

    只有这一种场景有本地 ACE 反作弊、减特征才有意义。以下一律返回 False：
      * 云游戏（browser 设备）
      * 手机投屏内置引擎 / 桌面端（NectarLink 窗口）
      * 远控串流窗口（UU远程/ToDesk/向日葵/Parsec/Moonlight）
      * 设备管理器还没准备好（保守跳过，宁可不启用也不误开）

    判定用 device_manager 上现成的模式标志，不新开线程、不改框架状态。
    """
    if device_manager is None:
        return False
    for flag in ('stream_window_mode', 'phone_mirror_mode', 'phone_mirror_engine_mode'):
        if getattr(device_manager, flag, False):
            return False
    try:
        if getattr(device_manager, 'in_child_session', False):
            return False
    except Exception:
        pass
    try:
        preferred = device_manager.get_preferred_device()
    except Exception:
        preferred = None
    if isinstance(preferred, dict):
        # 云游戏设备 id 就是 browser; 投屏伪设备带 phone_mirror 标记
        if str(preferred.get('device', '')).lower() == 'browser':
            return False
        if preferred.get('phone_mirror'):
            return False
    # 没拿到设备信息时保守返回 False：宁可 PC 端也不误开到投屏/云游戏上。
    return preferred is not None


def should_enable(device_manager) -> bool:
    """综合配置与设备：enable 为真，且（不限制 PC 或当前确为本地 PC exe）。"""
    cfg = load_config()
    if not cfg['enable']:
        return False
    if cfg['only_pc_exe']:
        return is_local_pc_exe(device_manager)
    return True
