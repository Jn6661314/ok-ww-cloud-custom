"""编队下拉的中英文搜索纯函数测试。

不创建 Qt 控件, 只验证显示项构造与"输入中文/英文都能唯一选中"的规则。
"""

import os
import sys
import unittest
from unittest.mock import patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from ok.ui.qt.tasks import config_editors  # noqa: E402


TRANSLATIONS = {'Cartethyia': '卡提希娅', 'Mornye': '莫宁'}


class SearchableDropdownTest(unittest.TestCase):

    def setUp(self):
        self.options = ['', 'Cartethyia', 'Mornye']
        patcher = patch.object(config_editors, '_app_tr',
                               side_effect=lambda text: TRANSLATIONS.get(text, text))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.display_items, self.mapping, self.reverse = config_editors.build_searchable_choices(
            self.options)

    def test_display_items_contain_both_languages(self):
        self.assertEqual(self.display_items, ['(空)', '卡提希娅 (Cartethyia)', '莫宁 (Mornye)'])
        self.assertEqual(self.reverse['Cartethyia'], '卡提希娅 (Cartethyia)')

    def test_chinese_and_english_fragments_resolve(self):
        for text, expected in (
                ('卡提', 'Cartethyia'),
                ('cartethyia', 'Cartethyia'),
                ('CART', 'Cartethyia'),
                ('莫宁', 'Mornye'),
                ('Mornye', 'Mornye'),
                ('莫宁 (Mornye)', 'Mornye'),
                ('(空)', ''),
        ):
            with self.subTest(text=text):
                self.assertEqual(config_editors.resolve_searchable_choice(text, self.mapping), expected)

    def test_ambiguous_or_unknown_fragment_does_not_write_config(self):
        self.assertIsNone(config_editors.resolve_searchable_choice('', self.mapping))
        self.assertIsNone(config_editors.resolve_searchable_choice('不存在', self.mapping))


if __name__ == '__main__':
    unittest.main()
