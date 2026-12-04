"""三合一菜单配置迁移测试。

把「手机投屏」「远控串流窗口(试验性)」并进「MuMu 安卓 Config」时,
用户的旧设置不能丢; 两个菜单都有 Enable, 远控串流的要改名成
远控串流Enable, 否则会把手机投屏开关覆盖掉。
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src import mirror_stream_config as migration  # noqa: E402


class MirrorStreamMigrationTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            'OKWW_CONFIG_DIR': self.tmp.name,
            'OKWW_FORCE_MIGRATION': '1',
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, name, data):
        with open(os.path.join(self.tmp.name, f'{name}.json'), 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)

    def read(self, name):
        path = os.path.join(self.tmp.name, f'{name}.json')
        if not os.path.isfile(path):
            return None
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def test_merges_old_settings_and_removes_old_files(self):
        self.write(migration.OLD_PHONE_MIRROR, {
            'Enable': True, '模式': '桌面端', '画面宽度': '1280',
        })
        self.write(migration.OLD_STREAM_WINDOW, {
            'Enable': True, 'Preset': 'Moonlight', 'Window Title': '主机',
        })

        self.assertTrue(migration.migrate_mirror_stream_config(verbose=False))

        merged = self.read(migration.MERGED_MENU_NAME)
        self.assertTrue(merged['Enable'], '手机投屏开关不能丢')
        self.assertEqual(merged['模式'], '桌面端')
        self.assertEqual(merged['画面宽度'], '1280')
        self.assertTrue(merged['远控串流Enable'], '远控开关要映射到新键')
        self.assertEqual(merged['Preset'], 'Moonlight')
        self.assertEqual(merged['Window Title'], '主机')
        self.assertIsNone(self.read(migration.OLD_PHONE_MIRROR))
        self.assertIsNone(self.read(migration.OLD_STREAM_WINDOW))

    def test_existing_target_wins(self):
        self.write(migration.MERGED_MENU_NAME, {'Enable': False, '模式': '内置引擎'})
        self.write(migration.OLD_PHONE_MIRROR, {'Enable': True, '模式': '桌面端', '码率': '900000'})

        self.assertTrue(migration.migrate_mirror_stream_config(verbose=False))

        merged = self.read(migration.MERGED_MENU_NAME)
        self.assertFalse(merged['Enable'], '用户已经在新版改过的值不该被旧文件覆盖')
        self.assertEqual(merged['模式'], '内置引擎')
        self.assertEqual(merged['码率'], '900000', '目标缺失的键仍要从旧文件补齐')

    def test_no_old_files_is_noop(self):
        self.assertFalse(migration.migrate_mirror_stream_config(verbose=False))
        self.assertIsNone(self.read(migration.MERGED_MENU_NAME))

    def test_not_real_startup_does_not_touch_user_files(self):
        self.write(migration.OLD_PHONE_MIRROR, {'Enable': True})
        with patch.dict(os.environ, {'OKWW_FORCE_MIGRATION': ''}):
            with patch.object(sys, 'argv', ['pytest']):
                self.assertFalse(migration.migrate_mirror_stream_config(verbose=False))
        self.assertIsNotNone(self.read(migration.OLD_PHONE_MIRROR))
        self.assertIsNone(self.read(migration.MERGED_MENU_NAME))


if __name__ == '__main__':
    unittest.main()
