"""Consumer behavior for deferred QQ Markdown and translated panel help."""
import logging
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import sys
from typing_extensions import Self

from mcdreforged.utils import translation_utils
from ruamel.yaml import YAML

from botqraft.message.qtext.text import QText, QMarkdown, escape_markdown
from botqraft.panel.panel_synchronizer import PanelState, PanelSynchronizer
from botqraft.plugin.plugin_registry import HelpMessage
from botqraft.translation.translation_manager import TranslationManager


class LazyTranslationTests(unittest.TestCase):
    def setUp(self: Self) -> None:
        self.runtime = SimpleNamespace(logger=logging.getLogger('botqraft.lazy_translation.tests'),
                                       get_language=lambda: 'en_us')
        self.manager = TranslationManager(self.runtime)
        self.manager.language = 'en_us'
        self.runtime.translation_manager = self.manager
        for language, values in (
            ('en_us', {'template': '# English {value}', 'title': 'A * title', 'body': '{title}: {value}'}),
            ('zh_cn', {'template': '# \u4e2d\u6587 {value}', 'title': '\u6807\u9898 *', 'body': '{title}: {value}'}),
        ):
            translation_utils.update_storage(self.manager.translations, language, {'test': values})

    def test_markdown_mode_retains_template_and_escapes_plain_values(self: Self) -> None:
        plain = '*untrusted* <tag>'
        delayed = self.manager.rtr('test.template', markdown=True, value=plain)
        result = self.manager.evaluate(delayed, language='en_us')
        self.assertIsInstance(result, QMarkdown)
        self.assertEqual(result.to_payload()['markdown']['content'], '# English ' + escape_markdown(plain))
        concrete = self.manager.evaluate(self.manager.rtr('test.template', markdown=True, value=QText(plain)), language='en_us')
        self.assertEqual(concrete.to_plain_text(), result.to_plain_text())
        preserved = self.manager.evaluate(self.manager.rtr('test.template', markdown=True, value=QMarkdown('**trusted**')), language='en_us')
        self.assertEqual(preserved.to_plain_text(), '# English **trusted**')

    def test_nested_translation_and_copy_use_each_evaluation_language(self: Self) -> None:
        delayed = self.manager.rtr('test.body', markdown=True, title=self.manager.rtr('test.title'), value='*value*')
        copied = delayed.copy()
        english = self.manager.evaluate(copied, language='en_us')
        chinese = self.manager.evaluate(copied, language='zh_cn')
        self.assertEqual(english.to_plain_text(), 'A \\* title: \\*value\\*')
        self.assertEqual(chinese.to_plain_text(), '\u6807\u9898 \\*: \\*value\\*')
        self.assertIsInstance(chinese, QMarkdown)

    def test_immediate_translation_keeps_markdown_named_formatter_value(self: Self) -> None:
        translation_utils.update_storage(self.manager.translations, 'en_us', {'test': {'named': '{markdown}'}})
        self.assertEqual(self.manager.tr('test.named', markdown='ordinary value'), 'ordinary value')

    def test_panel_resolves_configured_language_and_reports_missing_help(self: Self) -> None:
        help_text = self.manager.rtr('test.panel')
        record = HelpMessage(None, '/example', help_text)
        self.runtime.plugin_manager = SimpleNamespace(registry_storage=SimpleNamespace(panel_help_messages=[record], translations={}))
        self.runtime.get_language = lambda: 'zh_cn'
        translation_utils.update_storage(self.manager.translations, 'en_us', {'test': {'panel': 'English panel'}})
        translation_utils.update_storage(self.manager.translations, 'zh_cn', {'test': {'panel': '\u4e2d\u6587\u9762\u677f'}})
        with TemporaryDirectory(prefix='botqraft-lazy-panel-') as directory:
            panels = PanelSynchronizer(self.runtime, Path(directory) / 'panels.json')
            panels._capture()
            self.assertEqual(panels._desired['group'], (('/example', '\u4e2d\u6587\u9762\u677f', False),))
            self.assertEqual(panels.get_status('group').state, PanelState.PENDING)
            self.runtime.plugin_manager.registry_storage.panel_help_messages = [
                HelpMessage(None, '/example', self.manager.rtr('test.missing')),
            ]
            panels._capture()
            self.assertEqual(panels.get_status('group').state, PanelState.FAILED)
            self.assertIn('test.missing', panels.get_status('group').reason)
            self.assertIsInstance(panels._invalid['group'], KeyError)
            self.assertEqual(panels._desired['group'], ())


class JrrpDeferredTemplateTests(unittest.TestCase):
    def test_language_resources_resolve_nested_fortune_and_submission(self: Self) -> None:
        package = '_botqraft_jrrp_translation_regression'
        plugin_root = Path(__file__).resolve().parents[1] / 'example_plugins' / 'qq_jrrp' / 'qq_jrrp'
        spec = importlib.util.spec_from_file_location(package, plugin_root / '__init__.py',
                                                     submodule_search_locations=[str(plugin_root)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[package] = module
        spec.loader.exec_module(module)
        self.addCleanup(lambda: [sys.modules.pop(name, None) for name in tuple(sys.modules)
                                 if name == package or name.startswith(package + '.')])
        Sentence = sys.modules[package + '.storage'].Sentence
        from datetime import date
        runtime = SimpleNamespace(logger=logging.getLogger('botqraft.jrrp.translation.tests'),
                                  get_language=lambda: 'en_us')
        manager = TranslationManager(runtime)
        manager.language = 'en_us'
        server = SimpleNamespace(rtr=manager.rtr, tr=manager.tr)
        root = Path(__file__).resolve().parents[1] / 'example_plugins' / 'qq_jrrp' / 'lang'
        for language in ('en_us', 'zh_cn'):
            with (root / (language + '.yml')).open(encoding='utf8') as resource:
                translation_utils.update_storage(manager.translations, language, YAML(typ='safe').load(resource))
        fortune = module.fortune_markdown(server, 45, Sentence('sender', '*literal*\nnext', 'author *'), date(2026, 10, 5))
        english = manager.evaluate(fortune, language='en_us').to_plain_text()
        chinese = manager.evaluate(fortune, language='zh_cn').to_plain_text()
        self.assertIn('# Daily fortune', english)
        self.assertIn('# \u4eca\u65e5\u4eba\u54c1', chinese)
        self.assertIn('2026\\-10\\-05', english)
        self.assertIn('2026\u5e7410\u670805\u65e5', chinese)
        self.assertIn('> \\*literal\\*\n> next', chinese)
        self.assertIn('author \\*', chinese)


if __name__ == '__main__':
    unittest.main()
