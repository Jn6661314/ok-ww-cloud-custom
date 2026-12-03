# -*- coding: utf-8 -*-
"""云鸣潮: 已经在无音区里却退不出去时不能抛 CannotFindException 炸掉日常。

真实日志 2026-12-03:
  08:35 farm_tacet -> has_claim_stamina False -> esc_cancel()
       -> click_dialog_left_button -> CannotFindException(找不到对话框左侧按钮)
  08:39 重启后仍在副本 -> ensure_main -> is_main -> esc_world_confirm()
       -> click_dialog_right_button -> CannotFindException(找不到对话框右侧按钮)
根因: 按 Esc 后只等 1 秒就找弹窗按钮, 云游戏延迟下必然找不到。
修复: 云游戏端多帧重试; 找不到时不抛异常, 交回上层重试/自恢复。
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
WORK = os.environ.get('OKWW_WORK', r'C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working')
os.chdir(WORK)
sys.path.insert(0, str(WORK))


def load_from_repo(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bwt = load_from_repo('src/task/BaseWWTask.py', '_base_ww_task_realm_exit_test')
BUTTON = SimpleNamespace(name='button')


def make_task(browser=True, in_realm=(True,), find_one=None):
    task = bwt.BaseWWTask.__new__(bwt.BaseWWTask)
    task.is_browser = lambda: browser
    task.in_realm = Mock(side_effect=list(in_realm))
    task.find_one = find_one or Mock(return_value=None)
    task.click = Mock()
    task.send_key = Mock()
    task.wait_in_team_and_world = Mock(return_value=True)
    task.next_frame = Mock()
    task.sleep = Mock()
    task.log_debug = Mock()
    task.log_warning = Mock()
    task.log_info = Mock()
    task.tr = lambda text: text
    task.handle_android_disconnect = Mock(return_value=False)
    task.in_team_and_world = Mock(return_value=True)
    task.logged_in = False
    return task


class CloudRealmExitTest(unittest.TestCase):

    def setUp(self):
        # logged_in 是写到 og.my_app 的 property, 单测里没有真实 app 对象。
        app_patch = patch.object(bwt.og, 'my_app',
                                 SimpleNamespace(logged_in=False), create=True)
        app_patch.start()
        self.addCleanup(app_patch.stop)

    def test_confirm_button_found_after_retries(self):
        # 每轮尝试会依次找 3 个候选按钮; 前 6 次调用都没有, 第 7 次才出现。
        calls = []

        def find_one(name):
            calls.append(name)
            return BUTTON if len(calls) == 7 else None

        task = make_task(in_realm=(True, False), find_one=Mock(side_effect=find_one))
        self.assertTrue(task.cloud_exit_realm())
        self.assertEqual(len(calls), 7)
        task.click.assert_called_once_with(BUTTON, after_sleep=1)
        self.assertEqual(task.sleep.call_count, 2)

    def test_no_confirm_button_does_not_raise(self):
        task = make_task(in_realm=(True, False), find_one=Mock(return_value=None))
        self.assertTrue(task.cloud_exit_realm())
        task.click.assert_not_called()
        task.log_debug.assert_called()

    def test_still_in_realm_returns_false_without_exception(self):
        task = make_task(in_realm=(True, True), find_one=Mock(return_value=None))
        self.assertFalse(task.cloud_exit_realm())

    def test_esc_cancel_cloud_no_dialog_does_not_raise(self):
        task = make_task(in_realm=(True,))
        task.cloud_exit_realm = Mock(return_value=True)
        task.esc_cancel()
        task.send_key.assert_called_once_with('esc', after_sleep=0.5)
        task.click.assert_not_called()
        task.cloud_exit_realm.assert_called_once_with(send_esc=False)

    def test_esc_cancel_cloud_clicks_cancel_when_found(self):
        task = make_task(in_realm=(False,), find_one=Mock(return_value=BUTTON))
        task.cloud_exit_realm = Mock(return_value=True)
        task.esc_cancel()
        task.click.assert_called_once_with(BUTTON, after_sleep=1)
        task.cloud_exit_realm.assert_not_called()

    def test_esc_cancel_cloud_stuck_in_realm_logs_warning(self):
        task = make_task(in_realm=(True,))
        task.cloud_exit_realm = Mock(return_value=False)
        task.esc_cancel()
        task.log_warning.assert_called()
        self.assertFalse(task.cloud_exit_realm.return_value)

    def test_esc_cancel_pc_keeps_original_path(self):
        task = make_task(browser=False)
        task.click_dialog_left_button = Mock(return_value=BUTTON)
        task.esc_cancel()
        task.send_key.assert_called_once_with('esc', after_sleep=1)
        task.click_dialog_left_button.assert_called_once_with()

    def test_is_main_cloud_waits_when_realm_exit_fails(self):
        task = make_task(in_realm=(True,))
        task.cloud_exit_realm = Mock(return_value=False)
        self.assertFalse(task.is_main())
        task.cloud_exit_realm.assert_called_once_with()

    def test_is_main_cloud_returns_true_after_exit(self):
        task = make_task(in_realm=(True,))
        task.cloud_exit_realm = Mock(return_value=True)
        self.assertTrue(task.is_main())

    def test_is_main_pc_keeps_esc_world_confirm(self):
        task = make_task(browser=False, in_realm=(True,))
        task.esc_world_confirm = Mock()
        self.assertTrue(task.is_main())
        task.esc_world_confirm.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
