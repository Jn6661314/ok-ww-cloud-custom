"""编队下拉的中英文搜索纯函数测试。

不创建 Qt 控件, 只验证显示项构造与"输入中文/英文都能唯一选中"的规则。
"""

import os
import sys
import unittest
from unittest.mock import Mock, patch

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

    def test_info_type_routes_to_read_only_row(self):
        """桌面端提示走只读文字行, 不写回配置。"""
        config = Mock()
        config.get_default.return_value = '请到远程串流开启 NectarLink 手机投屏'
        with patch.object(config_editors, 'InfoEditor') as editor:
            config_editors.config_editor(
                {'桌面端提示': {'type': 'info'}}, {}, config, '桌面端提示', None, None)
        editor.assert_called_once_with({}, config, '桌面端提示')


if __name__ == '__main__':
    unittest.main()
