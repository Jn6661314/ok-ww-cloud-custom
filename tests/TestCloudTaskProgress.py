# -*- coding: utf-8 -*-
"""云鸣潮: 用左侧任务栏 OCR 判断任务是否真的打完。

真实日志 2026-12-02 11:23:58~11:25:18:
  开始走向奖励 -> do_walk_to_box 30s timeout
  -> Tacet reward is unavailable and combat is still active. Resuming...
  -> 再次开始走向奖励 -> 30s timeout -> WaitFailedException -> 日常任务停止。
根因: 切波次时血条/锁定短暂无, auto combat 误判脱战。宝箱没刷新, 找不到图标。
修复: 只在浏览器端读左侧任务栏「清理残象 2/3」这类进度, 未完成就先续打,
      重试有上限; 仍找不到就交回上层自恢复, 不让异常炸掉整个日常任务。
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from ok.task.exceptions import WaitFailedException

ROOT = Path(__file__).resolve().parents[1]
WORK = os.environ.get('OKWW_WORK', r'C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working')
os.chdir(WORK)
sys.path.insert(0, str(WORK))


def load_from_repo(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bwt = load_from_repo('src/task/BaseWWTask.py', '_base_ww_task_progress_test')


def ocr_items(*texts):
    return [SimpleNamespace(name=text) for text in texts]


def make_task(browser=True, adb=False, ocr_texts=()):
    task = bwt.BaseWWTask.__new__(bwt.BaseWWTask)
    task.is_browser = lambda: browser
    task.is_adb = lambda: adb
    task.box_of_screen = Mock(return_value='task_progress_box')
    task.ocr = Mock(return_value=ocr_items(*ocr_texts))
    task.log_info = Mock()
    task.log_warning = Mock()
    task.log_debug = Mock()
    task.tr = lambda text: text
    task.sleep = Mock()
    task.combat_once = Mock()
    task.walk_to_box = Mock(return_value=True)
    task.walk_until_f = Mock()
    task.wait_combat = Mock(return_value=False)
    task.find_treasure_icon = Mock()
    task.find_f_with_claim_text = Mock()
    task.find_f_with_text = Mock()
    return task


class TaskProgressOcrTest(unittest.TestCase):

    def test_same_line_progress(self):
        task = make_task(ocr_texts=('清理残象 2/3',))
        self.assertEqual(task.get_task_progress(force=True), (2, 3))

    def test_full_width_progress(self):
        task = make_task(ocr_texts=('无音区挑战 １／３',))
        self.assertEqual(task.get_task_progress(force=True), (1, 3))

    def test_keyword_and_number_on_separate_lines(self):
        task = make_task(ocr_texts=('清理残象', '2 / 3'))
        self.assertEqual(task.get_task_progress(force=True), (2, 3))

    def test_unrelated_numbers_are_ignored(self):
        task = make_task(ocr_texts=('55', '119/240'))
        self.assertIsNone(task.get_task_progress(force=True))

    def test_pc_and_android_never_run_progress_ocr(self):
        task = make_task(browser=False, adb=True, ocr_texts=('清理残象 1/3',))
        self.assertIsNone(task.get_task_progress(force=True))
        task.ocr.assert_not_called()

    def test_incomplete_only_when_current_less_than_total(self):
        task = make_task(ocr_texts=('清理残象 2/3',))
        self.assertTrue(task.task_progress_incomplete(force=True))
        task.ocr.return_value = ocr_items('清理残象 3/3')
        self.assertFalse(task.task_progress_incomplete(force=True))
        task.ocr.return_value = ocr_items('清理残象')
        self.assertFalse(task.task_progress_incomplete(force=True))

    def test_cached_within_ttl(self):
        task = make_task(ocr_texts=('清理残象 1/3',))
        self.assertEqual(task.get_task_progress(), (1, 3))
        task.ocr.return_value = ocr_items('清理残象 3/3')
        self.assertEqual(task.get_task_progress(), (1, 3), '1 秒内应复用上次 OCR')
        self.assertEqual(task.get_task_progress(force=True), (3, 3))


class CloudTreasureRecoveryTest(unittest.TestCase):

    def test_incomplete_progress_fights_before_walking(self):
        """旧代码直接走宝箱, 白等 30 秒; 现在先续打, 进度达标后才找宝箱。"""
        task = make_task()
        task.ocr.side_effect = [ocr_items('清理残象 1/3'), ocr_items('清理残象 3/3')]
        task.walk_to_treasure()
        task.combat_once.assert_called_once()
        self.assertEqual(task.combat_once.call_args.kwargs['target'], True)
        task.walk_to_box.assert_called_once()

    def test_complete_progress_walks_directly(self):
        task = make_task(ocr_texts=('清理残象 3/3',))
        task.walk_to_treasure()
        task.combat_once.assert_not_called()
        task.walk_to_box.assert_called_once()

    def test_timeout_with_combat_still_active_resumes(self):
        task = make_task(ocr_texts=('清理残象 3/3',))
        task.walk_to_box.side_effect = [WaitFailedException(), True]
        task.wait_combat.return_value = True
        task.walk_to_treasure()
        task.combat_once.assert_called_once()
        self.assertEqual(task.walk_to_box.call_count, 2)

    def test_timeout_without_progress_gives_up_gracefully(self):
        """读不到进度也没战斗时, 交回上层而不是抛异常炸掉日常任务。"""
        task = make_task(ocr_texts=())
        task.walk_to_box.side_effect = WaitFailedException()
        self.assertIs(task.walk_to_treasure(), False)
        task.combat_once.assert_not_called()
        task.log_warning.assert_called()

    def test_retry_budget_is_bounded(self):
        task = make_task(ocr_texts=('清理残象 1/3',))
        task.walk_to_box.side_effect = WaitFailedException()
        self.assertIs(task.walk_to_treasure(_cloud_retries=bwt.CLOUD_TREASURE_RETRIES), False)
        self.assertEqual(task.walk_to_box.call_count, 1)
        task.combat_once.assert_not_called()

    def test_android_and_pc_behavior_unchanged(self):
        """手游端保留原有的续打路径, PC 端照旧抛 WaitFailedException。"""
        adb = make_task(browser=False, adb=True, ocr_texts=('清理残象 1/3',))
        adb.walk_to_box.side_effect = [WaitFailedException(), True]
        adb.wait_combat.return_value = True
        adb.walk_to_treasure()
        adb.combat_once.assert_called_once()
        adb.ocr.assert_not_called()

        pc = make_task(browser=False, adb=False)
        pc.walk_to_box.side_effect = WaitFailedException()
        with self.assertRaises(WaitFailedException):
            pc.walk_to_treasure()
        pc.ocr.assert_not_called()


if __name__ == '__main__':
    unittest.main()
