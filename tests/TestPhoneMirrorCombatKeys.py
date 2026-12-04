"""手机投屏角色连招依赖的键位修复回归。

症状: 不管什么角色都只普攻 + 间隔技能。已确认两个直接原因:
1. Echo Key 默认是 q, 但 q 以前不在投屏校准表里, 声骸技能永远发不出去;
2. 切人键没校准时 send_key 静默失败, 却仍推进 _android_current_index,
   后续用错角色的连招打。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src import phone_mirror_keymap as keymap  # noqa: E402
from src.task.BaseCombatTask import BaseCombatTask  # noqa: E402
from src.task.BaseWWTask import BaseWWTask  # noqa: E402


class FakePhoneMirrorTask(BaseWWTask):
    """只提供 send_key 用到的两个属性, 不跑 BaseTask.__init__。"""

    def __init__(self):
        self.touch = SimpleNamespace(is_touch=True, is_phone_mirror=True)
        self._fake_executor = SimpleNamespace(interaction=Mock())

    @property
    def executor(self):
        return self._fake_executor


class KeyMappingTest(unittest.TestCase):

    def test_echo_key_is_calibratable(self):
        keys = [name for name, _label in keymap.CALIBRATION_KEYS]
        self.assertIn('q', keys, 'Echo Key 默认 q, 投屏下必须能校准成触点')

    def _task(self):
        return FakePhoneMirrorTask()

    def test_unmapped_combat_key_is_skipped(self):
        task = self._task()
        with patch.object(keymap, 'lookup', return_value=None):
            self.assertFalse(task.send_key('q'))
        task.executor.interaction.send_key.assert_not_called()

    def test_unmapped_custom_liberation_key_is_skipped(self):
        # 用户把大招绑到自定义键时, 它不在 CALIBRATION_KEYS 里, 但一样必须
        # 有触点映射; 否则按键被静默吞掉, 表现就是"满能量不放大招"。
        task = self._task()
        with patch.object(keymap, 'lookup', return_value=None):
            self.assertFalse(task.send_key('c'))
        task.executor.interaction.send_key.assert_not_called()

    def test_mapped_semantic_key_goes_to_touch(self):
        task = self._task()
        with patch.object(keymap, 'CALIBRATION_KEYS',
                          keymap.CALIBRATION_KEYS + [('battle_pass', '战令')]), \
                patch.object(keymap, 'lookup', return_value=(0.5, 0.5)):
            self.assertTrue(task.send_key('battle_pass'))
        task.executor.interaction.send_key.assert_called_once_with('battle_pass', down_time=0.02)


class SwitchIndexTest(unittest.TestCase):

    def test_failed_phone_mirror_switch_does_not_advance(self):
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=True))
        self.assertFalse(BaseCombatTask._android_switch_key_delivered(task, False))

    def test_other_paths_keep_original_behavior(self):
        phone = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=True))
        mumu = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=False))
        self.assertTrue(BaseCombatTask._android_switch_key_delivered(phone, None))
        self.assertTrue(BaseCombatTask._android_switch_key_delivered(phone, True))
        self.assertTrue(BaseCombatTask._android_switch_key_delivered(mumu, False))


if __name__ == '__main__':
    unittest.main()
