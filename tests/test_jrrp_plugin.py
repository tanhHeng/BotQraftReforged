"""Consumer-visible invariants of the GPL qq_jrrp example plugin."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


# Use an isolated package name, so Runtime can load/unload the actual plugin
# independently of these helper-level tests.
_PACKAGE = '_botqraft_jrrp_regression'
_ROOT = Path(__file__).resolve().parents[1] / 'example_plugins' / 'qq_jrrp' / 'qq_jrrp'


def setUpModule():
    global _MODULE, _FORTUNE, _STORAGE, Sentence, SentenceStore
    spec = importlib.util.spec_from_file_location(_PACKAGE, _ROOT / '__init__.py',
                                                  submodule_search_locations=[str(_ROOT)])
    _MODULE = importlib.util.module_from_spec(spec)
    sys.modules[_PACKAGE] = _MODULE
    spec.loader.exec_module(_MODULE)
    _FORTUNE = sys.modules[_PACKAGE + '.fortune']
    _STORAGE = sys.modules[_PACKAGE + '.storage']
    Sentence = _STORAGE.Sentence
    SentenceStore = _STORAGE.SentenceStore


def tearDownModule():
    for name in tuple(sys.modules):
        if name == _PACKAGE or name.startswith(_PACKAGE + '.'):
            del sys.modules[name]


class FortuneTests(unittest.TestCase):
    def test_numeric_and_openid_scores_preserve_upstream_algorithm(self):
        today = date(2026, 10, 5)
        for user_id, expected in (
            ('123456', 45), ('user-a', 61), ('user-b', 63),
        ):
            with self.subTest(user_id=user_id):
                self.assertEqual(_FORTUNE.daily_luck(user_id, today), expected)
        self.assertEqual(_FORTUNE.daily_luck('000123456', today), 45)
        # Non-ASCII decimal characters use the hash branch, not int().
        self.assertEqual(_FORTUNE.daily_luck('\uff11\uff12\uff13\uff14\uff15\uff16', today), 76)

    def test_luck_categories_at_every_score_boundary(self):
        for low, high, category in (
            (0, 15, 'great_luck'), (16, 32, 'luck'), (33, 49, 'small_luck'),
            (50, 65, 'small_misfortune'), (66, 82, 'misfortune'), (83, 100, 'great_misfortune'),
        ):
            self.assertEqual(_FORTUNE.luck_category(low), category)
            self.assertEqual(_FORTUNE.luck_category(high), category)


class SubmissionTests(unittest.TestCase):
    def test_multiline_protocol_preserves_internal_line_breaks(self):
        payload = "'''\n first\nsecond \n'''\n author\nbook "
        sentence = _MODULE.parse_submission(payload, 'app:group:user')
        self.assertEqual((sentence.sender, sentence.sentence, sentence.source),
                         ('app:group:user', ' first\nsecond ', 'author\nbook'))

    def test_missing_markers_and_empty_sections_are_rejected(self):
        for payload in (
            '', 'text', "'''\ntext",
            "'''\n \n'''\nauthor",
            "'''\ntext\n'''\n ",
            "'''\ntext\n''' author",
            "!文本\ntext\n!出处\nauthor",
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(_MODULE.parse_submission(payload, 'app:group:user'))


class SentenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='botqraft-jrrp-store-')
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'luck_sentence.json'
        self.store = SentenceStore(self.path)

    def test_new_store_has_empty_pool_and_does_not_copy_other_data(self):
        (self.path.parent / 'old_luck_sentence.json').write_text(
            json.dumps([Sentence('legacy', 'old', 'source').to_record()]), encoding='utf8')
        self.assertIsNone(self.store.choose(45, date(2026, 10, 5)))
        self.assertIsNone(self.store.withdraw('missing', 'user'))
        self.assertFalse(self.path.exists())

    def test_withdrawal_targets_exact_record_and_checks_owner_or_privilege(self):
        first = Sentence('owner', 'duplicate', 'source')
        second = Sentence('owner', 'duplicate', 'source')
        self.store.add(first)
        self.store.add(second)
        before = self.path.read_bytes()
        with self.assertRaises(PermissionError):
            self.store.withdraw(first.id, 'other')
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.store.withdraw(first.id, 'owner'), first)
        self.assertIsNone(self.store.withdraw(first.id, 'owner'))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf8')), [second.to_record()])
        self.assertEqual(self.store.withdraw(second.id, 'other', privileged=True), second)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf8')), [])

    def test_corrupt_or_invalid_pool_is_never_overwritten(self):
        for content in (
            '{broken', '{}', '[false]',
            '[{"sender": true, "sentence": "text", "from": "source"}]',
            '[{"sender": "user", "sentence": "", "from": "source"}]',
            '[{"sender": "user", "sentence": "text", "from": 1}]',
        ):
            self.path.write_text(content, encoding='utf8')
            for action in (
                lambda: self.store.add(Sentence('app:group:user', 'new', 'source')),
                lambda: self.store.withdraw('missing', 'user'),
                lambda: self.store.choose(45, date(2026, 10, 5)),
            ):
                with self.subTest(content=content, action=action):
                    with self.assertRaises(ValueError):
                        action()
                    self.assertEqual(self.path.read_text(encoding='utf8'), content)

    def test_failed_atomic_replace_preserves_previous_pool_and_cleans_tempfile(self):
        old = Sentence('owner', 'old', 'source')
        self.store.add(old)
        before = self.path.read_bytes()
        with patch.object(Path, 'replace', side_effect=OSError('Replace failed')):
            with self.assertRaises(OSError):
                self.store.add(Sentence('owner', 'new', 'source'))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path})
        self.assertEqual(self.store.withdraw(old.id, 'owner'), old)

    def test_parallel_submissions_do_not_lose_records(self):
        sentences = [Sentence(f'owner-{index}', f'quote-{index}', 'source') for index in range(24)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(self.store.add, sentences))
        records = json.loads(self.path.read_text(encoding='utf8'))
        self.assertEqual({item['sender'] for item in records}, {item.sender for item in sentences})
        self.assertEqual(len(records), len(sentences))

    def test_daily_choices_follow_exactly_three_upstream_seeds(self):
        sentences = [Sentence('owner', f'quote-{index}', 'source') for index in range(20)]
        for sentence in sentences:
            self.store.add(sentence)
        today, number = date(2026, 10, 5), 45
        # Upstream seeds random.Random(yymmdd + luck + variant); indices recorded for 20 quotes on 2026-10-05.
        for variant, expected_index in ((0, 12), (1, 19), (2, 17)):
            with patch.object(_STORAGE.random, 'randint', return_value=variant):
                self.assertEqual(self.store.choose(number, today), sentences[expected_index])


if __name__ == '__main__':
    unittest.main()
