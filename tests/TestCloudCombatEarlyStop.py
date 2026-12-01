# -*- coding: utf-8 -*-
"""云鸣潮: 目标标记还在(任务没完成)却提前停止自动战斗的回归测试。

真实日志 2026-12-01 11:20~11:22:
  11:21:03,346 Mornye:click_liberation end
  11:21:03,346 BaseCombatTask:combat check not in combat
  11:21:05,389 AutoCombatTask:auto_combat_task_out_of_combat 65 ...
根因有两处:
1. 大招动画期间 in_liberation=True 让 in_combat() 直接放行, 但"无敌人"计时器
   没有暂停; 动画结束那一帧用旧计时器判脱战。
2. 云游戏血条 3 秒宽限到期后, target_enemy() 3 秒超时失败会绕过
   CLOUD_NO_ENEMY_EXIT_SECONDS=6 秒窗口直接 reset_to_false。
修复后两处都必须保留"任务还没打完就继续打"的行为。
"""
import importlib.util
import os
import sys
import time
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


cc = load_from_repo('src/combat/CombatCheck.py', '_combat_check_early_stop_test')
# BaseCombatTask 从 WORK 的 src.combat.CombatCheck 导入常量; restore 之前那份
# 还是旧代码, 这里补上常量让测试文件在部署前后都能加载(被测逻辑仍来自仓库)。
import src.combat.CombatCheck as work_combat_check  # noqa: E402
if not hasattr(work_combat_check, 'CLOUD_CHECK_FALSE_GRACE'):
    work_combat_check.CLOUD_CHECK_FALSE_GRACE = cc.CLOUD_CHECK_FALSE_GRACE
bct = load_from_repo('src/task/BaseCombatTask.py', '_base_combat_early_stop_test')


def make_cloud_check(no_enemy_seconds):
    check = cc.CombatCheck.__new__(cc.CombatCheck)
    check.is_browser = lambda: True
    check.is_adb = lambda: False
    check.in_liberation = False
    check._in_combat = True
    check.target_enemy_retry_count = 0
    check.target_enemy_time_out = 3
    check.combat_end_condition = None
    check.last_in_realm_not_combat = 0
    check._no_enemy_since = time.monotonic() - no_enemy_seconds
    check._cloud_health_lost_at = time.time() - no_enemy_seconds
    check._cloud_check_false_since = 0
    check.scene = SimpleNamespace(in_combat=lambda: None, set_in_combat=Mock(return_value=True))
    check.check_f_break = Mock()
    check.get_current_char = lambda: None
    check.on_combat_check = Mock(return_value=True)
    check.has_target = Mock(return_value=False)
    check.check_health_bar = Mock(return_value=False)
    check.should_check_monthly_card = Mock(return_value=False)
    check.target_enemy = Mock(return_value=False)
    check.reset_to_false = Mock(return_value=False)
    check.log_warning = Mock()
    check.log_info = Mock()
    check.tr = lambda text: text
    return check


class RetargetWindowTest(unittest.TestCase):

    def test_cloud_keeps_fighting_when_retarget_fails_inside_window(self):
        """血条宽限已过期但仍在 6 秒窗口内: 重锁失败也不能停。旧代码这里会 reset。"""
        check = make_cloud_check(4.0)
        self.assertTrue(check.do_check_in_combat(False))
        check.reset_to_false.assert_not_called()
        check.scene.set_in_combat.assert_called_once()

    def test_cloud_still_exits_after_real_no_enemy_window(self):
        """真没敌人超过 6 秒仍要收尾, 不能无限续命。"""
        check = make_cloud_check(7.0)
        self.assertFalse(check.do_check_in_combat(False))
        check.reset_to_false.assert_called_once()

    def test_pc_behavior_unchanged(self):
        """PC 端 2 秒窗口: 重锁失败应照旧立刻退出。"""
        check = make_cloud_check(2.5)
        check.is_browser = lambda: False
        check._no_enemy_since = time.monotonic() - 2.5
        self.assertFalse(check.do_check_in_combat(False))
        check.reset_to_false.assert_called_once()


class TimerResetTest(unittest.TestCase):

    def test_reset_no_enemy_timers_clears_all_grace_clocks(self):
        check = cc.CombatCheck.__new__(cc.CombatCheck)
        check._no_enemy_since = 123
        check._cloud_health_lost_at = 456
        check._cloud_check_false_since = 789
        check.reset_no_enemy_timers()
        self.assertEqual(check._no_enemy_since, 0)
        self.assertEqual(check._cloud_health_lost_at, 0)
        self.assertEqual(check._cloud_check_false_since, 0)

    def test_liberation_end_restarts_combat_window(self):
        """大招动画开始/结束都要刷新计时器, 否则动画后一帧就判脱战。"""
        task = object.__new__(bct.BaseCombatTask)
        task._in_liberation = False
        task.reset_no_enemy_timers = Mock()
        task.next_frame = Mock()
        task.send_key = Mock()
        clock = [0.0]

        def fake_time():
            clock[0] += 1.0
            return clock[0]

        with patch.object(bct.time, 'time', fake_time):
            task.send_key_and_wait_animation('r', lambda: clock[0] > 8)
        self.assertGreaterEqual(task.reset_no_enemy_timers.call_count, 2,
                                '动画开始和结束都必须重置无敌人计时器')
        self.assertFalse(task._in_liberation)


class CheckDebounceTest(unittest.TestCase):

    def make_task(self, browser):
        task = object.__new__(bct.BaseCombatTask)
        task.is_browser = lambda: browser
        task.in_combat = Mock(return_value=False)
        task._cloud_check_false_since = 0
        task._in_combat = True
        task.skip_combat_check = False
        return task

    def test_cloud_single_false_frame_does_not_fail_check(self):
        task = self.make_task(browser=True)
        with patch.object(bct.time, 'monotonic', side_effect=[100.0, 100.1]):
            self.assertFalse(task._combat_check_failed())
            self.assertFalse(task._combat_check_failed(), '第一帧失败必须再观察, 不能直接退出')
        self.assertEqual(task._cloud_check_false_since, 100.0)

    def test_cloud_continuous_false_eventually_fails(self):
        task = self.make_task(browser=True)
        with patch.object(bct.time, 'monotonic', side_effect=[100.0, 102.5]):
            self.assertFalse(task._combat_check_failed())
            self.assertTrue(task._combat_check_failed(), '连续 2.5 秒失败才确认脱战')

    def test_cloud_recovered_frame_resets_debounce(self):
        task = self.make_task(browser=True)
        with patch.object(bct.time, 'monotonic', return_value=100.0):
            self.assertFalse(task._combat_check_failed())
            task.in_combat.return_value = True
            self.assertFalse(task._combat_check_failed())
        self.assertEqual(task._cloud_check_false_since, 0)

    def test_pc_has_no_debounce(self):
        task = self.make_task(browser=False)
        self.assertTrue(task._combat_check_failed(), 'PC 仍是单帧判定')


if __name__ == '__main__':
    unittest.main()
