"""随包 coco 工坊离线种子的完整性、去重合并与配队接入测试。

数据本体在 workshop_cache/coco_index.json + coco_codes/*.zip，由 restore 部署到
configs/workshop_cache；这里测的是部署后的真实状态，不读开发机上的源仓库。
"""
import json
import os
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from ok.util.config import Config

from src.char.CustomCharLoader import inspect_team_archive
from src.endgame import axis_catalog, planner
from src.endgame.characters import all_characters
from src.endgame.roster import Roster
from src.endgame.settings import OPTIONS_DEFAULT, plan_options


class EndgameCocoWorkshopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(Config.config_folder) / 'workshop_cache'
        cls.index_path = cls.root / axis_catalog.COCO_BUNDLED_INDEX
        cls.index = json.loads(cls.index_path.read_text(encoding='utf-8')) \
            if cls.index_path.is_file() else []

    def test_index_shape(self):
        self.assertEqual(len(self.index), 31)
        self.assertEqual(len({code['filename'] for code in self.index}), 31)
        for code in self.index:
            self.assertEqual(code.get('source'), 'coco-ww-char-code')
            self.assertEqual(len(code['members']), 3)
            self.assertEqual(len(code['team'].split(',')), 3)
            self.assertIsInstance(code.get('runtime_missing'), list)

    def test_every_archive_importable(self):
        for code in self.index:
            archive = self.root / 'coco_codes' / code['filename']
            self.assertTrue(archive.is_file(), archive)
            info = inspect_team_archive(archive)
            self.assertEqual(len(info['team']), 3)
            self.assertEqual(info['manifest']['team'], code['team'])
            self.assertEqual(info['manifest']['author'], code['author'])

    def test_blank_credits_only_filled_with_unknown(self):
        # 原始 team.json 里缺作者/版本的有 5 队；只允许填 unknown，非空作者必须原样保留
        self.assertEqual(sum(1 for code in self.index if code['author'] == 'unknown'), 5)
        self.assertTrue(any(code['author'] == '楽山' for code in self.index))

    def test_bundled_codes_merge_without_duplicates(self):
        bundled = axis_catalog.bundled_coco_codes()
        self.assertEqual(len(bundled), 31)
        merged = axis_catalog.load_cached_workshop_codes(
            path=self.root / '__missing_runtime_cache__.json')
        filenames = [code.get('filename') for code in merged]
        self.assertEqual(len(filenames), len(set(filenames)))
        self.assertEqual(len(merged), len(bundled))

    def test_runtime_blockers_marked(self):
        blocked = [code for code in self.index if code['runtime_missing']]
        self.assertEqual(len(blocked), 21)
        self.assertTrue(all(code['runtime_missing'] == ['src.combat.MacroKit'] for code in blocked))
        entries = axis_catalog.workshop_entries(self.index)
        marked = [entry for entry in entries if entry.runtime_missing]
        self.assertEqual(len(marked), 21)
        self.assertTrue(all(entry.runtime_missing == ('src.combat.MacroKit',) for entry in marked))

    def test_entries_are_workshop_candidates(self):
        entries = axis_catalog.workshop_entries(axis_catalog.bundled_coco_codes())
        self.assertEqual(len(entries), 31)
        self.assertTrue(all(entry.source == axis_catalog.SOURCE_WORKSHOP for entry in entries))
        self.assertTrue(any(entry.author == '楽山' for entry in entries))

    def test_planner_uses_workshop_axes(self):
        roster = Roster()
        for name in ('Aemeath', 'Linnai', 'Mornye', 'Verina', 'Sanhua', 'Camellya', 'Chisa', 'Hiyuki'):
            if name in all_characters():
                roster.set_owned(name)
                roster.set_chain(name, 6)
        entries = axis_catalog.build_catalog(include_local=False, include_native=True)
        mode = planner.MODE_MATRIX
        plan = planner.plan_mode(mode, entries, roster, plan_options(dict(OPTIONS_DEFAULT), mode))
        self.assertTrue(plan.picks)
        self.assertTrue(any(row.candidate.entry.source == axis_catalog.SOURCE_WORKSHOP
                            for row in plan.picks))


if __name__ == '__main__':
    unittest.main()
