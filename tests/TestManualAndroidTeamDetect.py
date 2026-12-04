"""配置页「识别当前编队」按钮的桥接测试。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src import android_team_detect as detect  # noqa: E402


class FakeDetectTask:

    def __init__(self, identity=('A', 'B', 'C')):
        self.identity = identity
        self.android_config = {
            'MuMu 编队角色1': 'Old1',
            'MuMu 编队角色2': 'Old2',
            'MuMu 编队角色3': '',
            'MuMu 编队': 'Old1,Old2',
        }
        self._android_reveal_done = True
        self._android_team_lock = ('Old1', 'Old2', None)
        self.during_call = None
        self.calls = 0

    def android_detect_team_identity_reveal(self):
        self.calls += 1
        self.during_call = dict(self.android_config)
        return self.identity


class PickTaskTest(unittest.TestCase):

    def test_prefers_running_task(self):
        running = FakeDetectTask()
        other = FakeDetectTask()
        executor = SimpleNamespace(current_task=running, onetime_tasks=[other])
        self.assertIs(detect.pick_task(executor), running)

    def test_falls_back_to_precreated_task(self):
        task = FakeDetectTask()
        executor = SimpleNamespace(current_task=None, onetime_tasks=[object(), task], trigger_tasks=[])
        self.assertIs(detect.pick_task(executor), task)

    def test_returns_none_without_capable_task(self):
        self.assertIsNone(detect.pick_task(SimpleNamespace(current_task=None)))


class DetectOnceTest(unittest.TestCase):

    def test_resets_guards_and_restores_manual_team(self):
        task = FakeDetectTask(identity=('A', 'B', 'C'))
        identity = detect.detect_once(task)
        self.assertEqual(identity, ('A', 'B', 'C'))
        self.assertFalse(task._android_reveal_done)
        self.assertIsNone(task._android_team_lock)
        self.assertEqual(task.during_call['MuMu 编队角色1'], '')
        self.assertEqual(task.during_call['MuMu 编队角色2'], '')
        self.assertEqual(task.during_call['MuMu 编队'], '')
        # 识别失败/成功后都要把用户手填值放回去, 由 write_back 决定覆盖。
        self.assertEqual(task.android_config['MuMu 编队角色1'], 'Old1')
        self.assertEqual(task.android_config['MuMu 编队'], 'Old1,Old2')


class WriteBackTest(unittest.TestCase):

    def test_writes_official_names_to_three_slots(self):
        config = {}
        written = detect.write_back(('canonical_a', 'canonical_b', None), config,
                                    lambda name: {'canonical_a': 'Cartethyia',
                                                  'canonical_b': 'Mornye'}.get(name, name))
        self.assertEqual(written, ['Cartethyia', 'Mornye', ''])
        self.assertEqual(config['MuMu 编队角色3'], '')

    def test_no_identity_does_not_touch_config(self):
        config = {'MuMu 编队角色1': 'Keep'}
        self.assertEqual(detect.write_back(None, config, str), [])
        self.assertEqual(config['MuMu 编队角色1'], 'Keep')


class SubmitManualDetectTest(unittest.TestCase):

    def test_submits_job_to_executor_and_reports(self):
        jobs = []

        class Executor:
            def submit(self, job, name=None):
                jobs.append((job, name))

        og = SimpleNamespace(executor=Executor())
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=True))
        with patch('ok.og', og), \
                patch.object(detect, 'pick_task', return_value=task), \
                patch.object(detect, 'detect_once', return_value=('A', 'B', 'C')), \
                patch.object(detect, 'write_back', return_value=['A', 'B', 'C']):
            with patch.object(task, 'android_config', {}, create=True):
                ok, message = detect.submit_manual_detect()
        self.assertTrue(ok)
        self.assertIn('后台开始', message)
        self.assertEqual(jobs[0][1], 'manual detect android team')
        # 真正执行时不应该在 Qt 线程抓屏。
        self.assertTrue(callable(jobs[0][0]))

    def test_rejects_non_phone_mirror(self):
        jobs = []

        class Executor:
            def submit(self, job, name=None):
                jobs.append(job)

        og = SimpleNamespace(executor=Executor())
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=False))
        with patch('ok.og', og), patch.object(detect, 'pick_task', return_value=task):
            ok, message = detect.submit_manual_detect()
            result = jobs[0]()  # job 仍然依赖上面的 patch, 必须在上下文里执行
        self.assertTrue(ok, '提交本身成功, 失败原因在后台 job 里')
        self.assertFalse(result[0])
        self.assertIn('不是手机投屏', result[1])


if __name__ == '__main__':
    unittest.main()
