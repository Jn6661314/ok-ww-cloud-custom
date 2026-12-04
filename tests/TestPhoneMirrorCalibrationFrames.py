"""键位校准窗口必须能在 NectarLink 桌面端模式下看到画面。

回归点: 校准窗口以前只连内置投屏内核的 socket 端口; 桌面端模式没有内核,
于是永远显示「拿不到投屏画面」。桌面端的画面来自 NectarLink 自己开的窗口,
要按窗口抓屏(并裁掉工具条/黑边), 而且不能把任务正在用的通道关掉。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from ok.device.capture_methods.phone_mirror import PhoneMirrorCaptureMethod  # noqa: E402
from ok.device.capture_methods.phone_mirror_socket import PhoneMirrorSocketCaptureMethod  # noqa: E402
from src import phone_mirror_frames as frames  # noqa: E402
from src.phone_mirror_keymap_ui import _attach_capture  # noqa: E402


class FakeWindow:
    def __init__(self, hwnd=123):
        self.hwnd = hwnd
        self.title = '手机 · NectarLink'
        self.refreshed = False

    def do_update_window_size(self):
        self.refreshed = True


class CalibrationFramesTest(unittest.TestCase):

    def tearDown(self):
        for capture in list(PhoneMirrorSocketCaptureMethod._instances):
            capture.close()

    def test_desktop_mode_reuses_the_task_capture(self):
        """任务已经在抓投屏窗口时, 直接复用, 不再开一条抓屏。"""
        capture = PhoneMirrorCaptureMethod(Mock())
        manager = SimpleNamespace(capture_method=capture, hwnd_window=FakeWindow())
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=True), \
                patch.object(frames, '_attach_desktop', side_effect=AssertionError('不该新建抓屏')):
            got, owned = frames.acquire(None)
        self.assertIs(got, capture)
        self.assertFalse(owned, '复用任务的通道时不能把自己当 owner')

    def test_desktop_mode_attaches_nectarlink_window_when_task_has_no_capture(self):
        """还没开始任务时, 从 HwndWindow 新建抓屏并裹上画面适配层。"""
        window = FakeWindow()
        manager = SimpleNamespace(capture_method=None, hwnd_window=window,
                                  windows_capture_config={'capture_method': ['WGC']},
                                  exit_event=None)
        inner = Mock()
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=True), \
                patch('ok.device.capture_methods.update.update_capture_method',
                      return_value=inner) as update:
            capture, owned = frames.acquire(None)

        self.assertTrue(owned)
        self.assertIsInstance(capture, PhoneMirrorCaptureMethod)
        self.assertIs(capture.inner, inner, '必须裁掉工具条/黑边, 否则校准坐标会整体偏移')
        self.assertIsNone(update.call_args.args[1], '不能拿任务正在用的抓屏去重建')
        self.assertIs(update.call_args.args[2], window)

    def test_desktop_mode_without_window_returns_none(self):
        """NectarLink 窗口没开时明确返回 None, 不要退回连不存在的内核端口。"""
        window = FakeWindow(hwnd=0)
        manager = SimpleNamespace(capture_method=None, hwnd_window=window,
                                  windows_capture_config={}, exit_event=None)
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=True), \
                patch('ok.device.capture_methods.update.update_capture_method') as update:
            capture, owned = frames.acquire(None)
        self.assertIsNone(capture)
        self.assertFalse(owned)
        self.assertTrue(window.refreshed, '应主动刷新一次窗口, 轮询线程可能还没认出来')
        update.assert_not_called()

    def test_engine_mode_still_uses_socket(self):
        engine = SimpleNamespace(port=45678, start=Mock(), wait_ready=Mock())
        with patch.object(frames, 'device_manager', return_value=None), \
                patch.object(frames, 'is_desktop_mode', return_value=False), \
                patch.object(PhoneMirrorSocketCaptureMethod, 'start', return_value=True):
            capture, owned = frames.acquire(engine)
        self.assertEqual(capture.port, 45678)
        self.assertTrue(owned)
        engine.start.assert_not_called()

    def test_engine_mode_starts_kernel_when_port_missing(self):
        engine = SimpleNamespace(port=None, start=Mock(return_value=True),
                                 wait_ready=Mock(return_value=True))
        # 真实内核 start/wait_ready 之后会把端口写回 engine.port。
        engine.wait_ready.side_effect = lambda timeout: (
            setattr(engine, 'port', 45678) or True)
        with patch.object(frames, 'device_manager', return_value=None), \
                patch.object(frames, 'is_desktop_mode', return_value=False), \
                patch.object(PhoneMirrorSocketCaptureMethod, 'start', return_value=True):
            capture, owned = frames.acquire(engine)
        engine.start.assert_called_once_with()
        engine.wait_ready.assert_called_once_with(timeout=3)
        self.assertTrue(owned)
        self.assertIsNotNone(capture)

    def test_mode_comes_from_phone_mirror_config(self):
        option = {'模式': '桌面端'}
        og = SimpleNamespace(global_config=SimpleNamespace(get_config=lambda name: option),
                             device_manager=None)
        with patch.object(frames, '_og', return_value=og):
            self.assertTrue(frames.is_desktop_mode())
        option['模式'] = '内置引擎'
        with patch.object(frames, '_og', return_value=og):
            self.assertFalse(frames.is_desktop_mode())

    def test_hint_tells_desktop_users_to_open_the_window(self):
        with patch.object(frames, 'is_desktop_mode', return_value=True):
            self.assertIn('NectarLink', frames.status_hint())
        with patch.object(frames, 'is_desktop_mode', return_value=False):
            self.assertIn('投屏内核', frames.status_hint())

    def test_can_show_detects_engine_port_without_starting_kernel(self):
        """内核没起来时 can_show 只报告不可用, 不会自作主张启动内核。"""
        engine = SimpleNamespace(port=None, start=Mock(), wait_ready=Mock())
        with patch.object(frames, 'device_manager', return_value=None), \
                patch.object(frames, 'is_desktop_mode', return_value=False):
            self.assertFalse(frames.can_show(engine))
        engine.start.assert_not_called()
        engine.port = 45678
        with patch.object(frames, 'device_manager', return_value=None), \
                patch.object(frames, 'is_desktop_mode', return_value=False):
            self.assertTrue(frames.can_show(engine))

    def test_can_show_detects_desktop_window(self):
        window = FakeWindow(hwnd=123)
        manager = SimpleNamespace(capture_method=None, hwnd_window=window)
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=True):
            self.assertTrue(frames.can_show())
        window.hwnd = 0
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=True):
            self.assertFalse(frames.can_show())
        self.assertTrue(window.refreshed, 'hwnd 未知时应主动刷新一次')

    def test_can_show_reuses_task_capture(self):
        capture = PhoneMirrorCaptureMethod(Mock())
        manager = SimpleNamespace(capture_method=capture, hwnd_window=None)
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=False):
            self.assertTrue(frames.can_show())
        manager.capture_method = Mock()
        with patch.object(frames, 'device_manager', return_value=manager), \
                patch.object(frames, 'is_desktop_mode', return_value=False):
            self.assertFalse(frames.can_show(), '普通抓屏不是投屏画面')

    def test_release_only_closes_own_channel(self):
        capture = Mock()
        frames.release(capture, False)
        capture.close.assert_not_called()
        frames.release(capture, True)
        capture.close.assert_called_once_with()

    def test_calibration_dialog_uses_the_shared_entry(self):
        capture = object()
        engine = object()
        with patch.object(frames, 'acquire', return_value=(capture, True)) as acquire:
            got, owned = _attach_capture(engine)
        acquire.assert_called_once_with(engine)
        self.assertIs(got, capture)
        self.assertTrue(owned)


if __name__ == '__main__':
    unittest.main()
