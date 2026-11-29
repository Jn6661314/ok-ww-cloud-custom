"""按 2026-11-29 ok-script.log 里的三处 Daily Task 崩溃补回归。

  1. android_book.find_book_tab 弱匹配分支用了一个没定义的 logger -> NameError;
  2. send_key('battle_pass') 被框架的 validate_key 拒绝 -> HotkeyConfigException;
  3. 预览窗口创建的 socket 抓屏没有 exit_event, 任务接手后 get_frame() 抛
     AttributeError, 启动流程反复报 "waiting for game to start error"。
"""

import os
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from ok.device.capture_methods.phone_mirror_socket import PhoneMirrorSocketCaptureMethod  # noqa: E402
from src.task import android_book  # noqa: E402
from src.task.BaseWWTask import BaseWWTask  # noqa: E402


class AndroidBookLoggerTest(unittest.TestCase):

    def test_weak_match_logs_without_name_error(self):
        """IoU 落在弱匹配区间时必须能走完, 不能把每日任务打断。"""
        frame = np.full((100, 100, 3), 255, dtype=np.uint8)
        template = np.full((20, 20, 3), 255, dtype=np.uint8)
        with patch.object(android_book, '_best_match',
                          return_value=(0.40, (0, 0), 10, 10)):
            hit = android_book.find_book_tab(frame, template)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit[4], 0.40)


class SemanticKeyTest(unittest.TestCase):

    def test_phone_mirror_semantic_key_bypasses_keyboard_validation(self):
        """battle_pass 不是合法键盘键名, 但投屏下它本来就是一次触点。"""
        class Interaction:
            def __init__(self):
                self.sent = []

            def send_key(self, key, down_time):
                self.sent.append((key, down_time))

        interaction = Interaction()
        fake = SimpleNamespace(
            touch=SimpleNamespace(is_touch=True, is_phone_mirror=True),
            executor=SimpleNamespace(interaction=interaction),
            sleep=lambda seconds: None,
        )
        with patch('src.phone_mirror_keymap.lookup', return_value=(0.62, 0.11)):
            result = BaseWWTask.send_key(fake, 'battle_pass', down_time=0.05, after_sleep=2)

        self.assertTrue(result)
        self.assertEqual(interaction.sent, [('battle_pass', 0.05)])


class SocketExitEventTest(unittest.TestCase):

    def tearDown(self):
        for capture in list(PhoneMirrorSocketCaptureMethod._instances):
            capture.close()

    def test_missing_exit_event_does_not_break_get_frame(self):
        capture = PhoneMirrorSocketCaptureMethod(45678)
        self.assertIsNotNone(capture.exit_event)
        self.assertTrue(hasattr(capture.exit_event, 'is_set'))
        with patch.object(capture, 'do_get_frame', return_value=None):
            self.assertIsNone(capture.get_frame())

    def test_framework_exit_event_is_used_when_given(self):
        event = threading.Event()
        capture = PhoneMirrorSocketCaptureMethod(45678, exit_event=event)
        self.assertIs(capture.exit_event, event)
        capture.exit_event = None
        self.assertIsNotNone(capture.exit_event, '再设回 None 也不能让 get_frame 炸掉')


if __name__ == '__main__':
    unittest.main()
