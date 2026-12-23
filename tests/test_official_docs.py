"""Official docs export boundaries; no live network required."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from botqraft.official_docs.converter import extract_page, render_page
from botqraft.official_docs.exporter import ExportResult, _prune_withdrawn, export_docs
from botqraft.official_docs.history import add_ignore_entry, check_history_target, commit_history, unignored_parent_repository
from botqraft.official_docs.discovery import bundle_routes
from botqraft.official_docs.fetch import AssetStore, FetchError, HttpClient, Response
from botqraft.official_docs.scope import DocumentScope


class OfflineClient(HttpClient):
    """Fails every request locally, standing in for an unreachable image host."""
    def __init__(self):
        super().__init__(0, 0)

    def get(self, url):
        raise FetchError('offline: ' + url)


class OfficialDocsTests(unittest.TestCase):
    def setUp(self):
        self.scope = DocumentScope()

    def render(self, body):
        markup = '<main class="page"><div class="theme-default-content">' + body + '</div></main>'
        page = extract_page(markup, self.scope.base_url)
        with tempfile.TemporaryDirectory() as directory:
            errors = []
            available = {self.scope.base_url, self.scope.base_url + 'deep/page.html'}
            output = render_page(page, self.scope, available, AssetStore(Path(directory), HttpClient(30, 0)), errors)
            self.assertEqual(errors, [])
            return output

    def test_autogen_routes_map_to_api_reference_directory(self):
        self.assertEqual(str(self.scope.output_path(self.scope.base_url + 'autogen/')), 'api-reference/index.md')
        self.assertEqual(str(self.scope.output_path(self.scope.base_url + 'autogen/api/users_me.get.html')), 'api-reference/api/users_me.get.md')

    def test_hidden_routes_and_index_aliases(self):
        script = 'const site={base:"/wiki/",pages:[{path:"/develop/api-v2/hidden/page.html"},{path:"/develop/api-v2/index.html"},{path:"/business/"}]}'
        self.assertEqual(bundle_routes(script, self.scope), {self.scope.base_url, self.scope.base_url + 'hidden/page.html'})

    def test_scope_rejects_other_directories_and_traversal(self):
        for href in ['https://example.com/wiki/develop/api-v2/page.html', '../api-v20/page.html', '%2e%2e/page.html', 'image.png']:
            self.assertIsNone(self.scope.canonical(href), href)
        self.assertEqual(self.scope.canonical('deep/index.html#section'), self.scope.base_url + 'deep/')
        self.assertEqual(str(self.scope.output_path(self.scope.base_url + 'deep/')), 'deep/index.md')

    def test_windows_reserved_and_forbidden_names_are_encoded(self):
        self.assertEqual(str(self.scope.output_path(self.scope.base_url + 'con.html')), '%63on.md')
        self.assertEqual(str(self.scope.output_path(self.scope.base_url + 'a%3Fb.html')), 'a%3Fb.md')

    def test_rejects_unsafe_page_paths(self) -> None:
        for suffix in ('/extra.html', '%2Fextra.html', 'deep//extra.html', '%2e%2e/other.html',
                       'deep/%5cother.html', '.GiT/config.html', 'deep./file.html', 'deep%20/file.html'):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                self.scope.output_path(self.scope.base_url + suffix)
        self.assertEqual(str(self.scope.output_path('C%3A/aux.html')), 'C%3A/%61ux.md')

    def test_external_paths_are_not_used_as_saved_images(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / 'outside.png'
            outside.write_bytes(b'outside')
            output = root / 'docs'
            output.mkdir()
            for path in (outside.as_posix(), '../outside.png', '..\\outside.png'):
                self.assertIsNone(AssetStore(output, OfflineClient(), {'image': path}).fallback('image'))

    def test_linked_directory_cannot_redirect_writes_or_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'docs'
            output.mkdir()
            outside = root / 'outside'
            outside.mkdir()
            old = outside / 'old.md'
            old.write_text(f'> Source: <{self.scope.base_url}old.html>\n', encoding='utf-8')
            link = output / 'deep'
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                if os.name != 'nt':
                    raise
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outside)], check=True)
            markup = ('<main class="page"><div class="theme-default-content"><h1>Doc</h1>'
                      f'<a href="{self.scope.base_url}deep/new.html">New</a></div></main>')
            with patch.object(HttpClient, 'text', side_effect=lambda url: (markup, url)):
                export_docs(output_dir=root / 'safe')
            self.assertIn('# Doc', (root / 'safe/deep/new.md').read_text(encoding='utf-8'))
            with patch.object(HttpClient, 'text', side_effect=lambda url: (markup, url)), self.assertRaises(ValueError):
                export_docs(output_dir=output)
            self.assertFalse((outside / 'new.md').exists())
            if link.is_symlink():
                # The aborted export wrote only index.md; pruning must stop at the link.
                self.assertEqual(_prune_withdrawn(output, self.scope, set()), (['index.md'], set()))
            else:
                with self.assertRaises(ValueError):
                    _prune_withdrawn(output, self.scope, set())
            self.assertTrue(old.exists())

    @unittest.skipUnless(os.name == 'posix', 'Windows does not allow colons in directory names')
    def test_export_skips_nonportable_user_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            notes = Path(directory) / 'notes:2025' / 'old.md'
            notes.parent.mkdir()
            content = f'> Source: <{self.scope.base_url}old.html>\n'
            notes.write_text(content, encoding='utf-8')
            markup = ('<script src="app.js"></script><main class="page">'
                      '<div class="theme-default-content"><h1>Doc</h1></div></main>')
            script = 'const site={base:"/wiki/",pages:[{path:"/develop/api-v2/"}]}'
            with patch.object(HttpClient, 'text', side_effect=[(markup, self.scope.base_url), (script, 'app.js')]):
                result = export_docs(output_dir=directory)
            self.assertTrue(result.complete)
            self.assertEqual(notes.read_text(encoding='utf-8'), content)

    def test_links_and_original_heading_ids(self):
        output = self.render('<h1 id="_1-标题"><a class="header-anchor">#</a>标题</h1><a href="deep/page.html#参数">详情</a><a href="missing.html">未导出</a>')
        self.assertTrue(output.startswith('> Source: <{}>\n'.format(self.scope.base_url)))
        self.assertIn('<a id="_1-标题"></a>', output)
        self.assertIn('# 标题', output)
        self.assertIn('[详情](deep/page.md#%E5%8F%82%E6%95%B0)', output)
        self.assertIn('[未导出](https://bot.q.qq.com/wiki/develop/api-v2/missing.html)', output)
        self.assertNotIn('header-anchor', output)

    def test_code_keeps_indentation_and_embedded_fences(self):
        output = self.render('<h1>Code</h1><div class="language-python"><pre><code>if True:\n    text = "```"\n\n    print(text)\n</code></pre></div>')
        self.assertIn('````python\nif True:\n    text = "```"\n\n    print(text)\n````', output)

    def test_tables_preserve_pipes_line_breaks_and_merged_cells(self):
        output = self.render('<h1>Tables</h1><table><tr><th>参数</th></tr><tr><td><code>a|b</code><br>下一行</td></tr></table><table><tr><td rowspan="2">合并</td><td>第一行</td></tr><tr><td>第二行</td></tr></table>')
        self.assertIn(r'`a\|b`<br>下一行', output)
        self.assertIn('<table><tr><td rowspan="2">合并</td>', output)

    def test_data_image_is_stored_by_content_hash(self):
        output = self.render('<h1>Image</h1><img src="data:image/png;base64,iVBORw0KGgo=">')
        self.assertRegex(output, r'!\[\]\(_assets/[0-9a-f]{64}\.png\)')

    def test_prune_removes_withdrawn_pages_and_orphan_images_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kept_url, failed_url, withdrawn_url = (self.scope.base_url + name for name in ('kept.html', 'failed.html', 'old/gone.html'))
            used, orphan = 'a' * 64 + '.png', 'b' * 64 + '.png'
            (root / '_assets').mkdir()
            (root / '_assets' / used).write_bytes(b'1')
            (root / '_assets' / orphan).write_bytes(b'2')
            (root / '_assets' / 'logo.png').write_bytes(b'3')
            (root / 'kept.md').write_text('> Source: <{}>\n\n![](_assets/{})\n'.format(kept_url, used), encoding='utf-8')
            (root / 'failed.md').write_text('> Source: <{}>\n'.format(failed_url), encoding='utf-8')
            (root / 'old').mkdir()
            (root / 'old' / 'gone.md').write_text('> Source: <{}>\n'.format(withdrawn_url), encoding='utf-8')
            (root / 'notes.md').write_text('# My notes\n', encoding='utf-8')
            removed, _ = _prune_withdrawn(root, self.scope, {self.scope.base_url, kept_url, failed_url})
            self.assertEqual(sorted(removed), ['_assets/' + orphan, 'old/gone.md'])
            self.assertFalse((root / 'old').exists())
            for name in ('kept.md', 'failed.md', 'notes.md', '_assets/' + used, '_assets/logo.png'):
                self.assertTrue((root / name).exists(), name)

    def test_image_mapping_survives_a_failed_page_until_withdrawal(self) -> None:
        base = self.scope.base_url
        page = base + 'image.html'
        image = 'https://invalid.example/a.png'
        saved = '_assets/' + hashlib.sha256(b'image').hexdigest() + '.png'
        home = ('<script src="app.js"></script><main class="page">'
                '<div class="theme-default-content"><h1>Home</h1></div></main>')
        markup = ('<main class="page"><div class="theme-default-content">'
                  f'<h1>Image</h1><img src="{image}"></div></main>')
        routes = 'const site={base:"/wiki/",pages:[{path:"/develop/api-v2/"},{path:"/develop/api-v2/image.html"}]}'
        for complete in (True, False):
            with self.subTest(complete=complete), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                manifest = root / 'manifest.json'
                with patch.object(HttpClient, 'text', side_effect=[(home, base), (routes, 'app.js'), (markup, page)]), \
                        patch.object(HttpClient, 'get', return_value=Response(image, 'image/png', b'image')):
                    self.assertTrue(export_docs(output_dir=root).complete)

                failure = [(home, base), (routes, 'app.js'), FetchError('page offline')] if complete else [FetchError('root offline')]
                with patch.object(HttpClient, 'text', side_effect=failure):
                    self.assertFalse(export_docs(output_dir=root).complete)
                self.assertEqual(json.loads(manifest.read_text(encoding='utf-8'))['assets'], {image: saved})

                with patch.object(HttpClient, 'text', side_effect=[(home, base), (routes, 'app.js'), (markup, page)]), \
                        patch.object(HttpClient, 'get', side_effect=FetchError('image offline')):
                    result = export_docs(output_dir=root)
                self.assertEqual(result.errors, [{'page': page, 'url': image, 'error': 'image offline'}])
                self.assertIn(f'![]({saved})', (root / 'image.md').read_text(encoding='utf-8'))
                self.assertEqual((root / saved).read_bytes(), b'image')
                self.assertEqual(json.loads(manifest.read_text(encoding='utf-8'))['assets'], {image: saved})

                with patch.object(HttpClient, 'text', side_effect=[(home, base), (routes.replace('image.html', ''), 'app.js')]):
                    result = export_docs(output_dir=root)
                self.assertCountEqual(result.removed, ['image.md', saved])
                self.assertFalse((root / saved).exists())
                self.assertEqual(json.loads(manifest.read_text(encoding='utf-8'))['assets'], {})

    def test_failed_image_reuses_copy_from_last_export(self):
        markup = '<main class="page"><div class="theme-default-content"><h1>Image</h1><img src="https://invalid.example/a.png"></div></main>'
        page = extract_page(markup, self.scope.base_url)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            saved = '_assets/' + 'c' * 64 + '.png'
            (root / '_assets').mkdir()
            (root / saved).write_bytes(b'png')
            errors = []
            output = render_page(page, self.scope, {self.scope.base_url}, AssetStore(root, OfflineClient(), {'https://invalid.example/a.png': saved}), errors)
            self.assertIn('![]({})'.format(saved), output)
            self.assertEqual(len(errors), 1)
            output = render_page(page, self.scope, {self.scope.base_url}, AssetStore(root, OfflineClient()), [])
            self.assertIn('![](https://invalid.example/a.png)', output)


class DocsHistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def git(self, *args, cwd):
        return subprocess.run(['git', '-c', 'core.quotepath=false', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8', check=True).stdout

    def commit(self, output: Path, complete: bool = True) -> str | None:
        result = ExportResult(2, 2 if complete else 1, output, [] if complete else [{'url': 'x', 'error': 'boom'}])
        result.written = {'a/页面.md', 'manifest.json', 'gone.md' if complete else 'new.md'}
        if not complete:
            result.removed = ['gone.md']
        return commit_history(output, result, 'https://bot.q.qq.com/wiki/develop/api-v2/')

    def test_history_target_needs_ignore_now_or_a_root_gitignore_to_prompt(self):
        self.git('init', '-q', cwd=self.root)
        output = self.root / 'qq_docs'
        for can_prompt in (False, True):
            with self.assertRaisesRegex(RuntimeError, 'not ignored'):
                check_history_target(output, can_ignore_later=can_prompt)
        (self.root / '.gitignore').write_bytes(b'/build/\r\n*.pyc')
        check_history_target(output, can_ignore_later=True)
        with self.assertRaisesRegex(RuntimeError, 'not ignored'):
            check_history_target(output, can_ignore_later=False)

    def test_add_ignore_entry_keeps_line_endings_and_detects_nested_repository(self):
        self.git('init', '-q', cwd=self.root)
        output = self.root / 'docs' / 'qq_docs'
        (self.root / '.gitignore').write_bytes(b'/build/\r\n*.pyc')
        self.assertEqual(unignored_parent_repository(output).resolve(), self.root.resolve())
        self.assertEqual(add_ignore_entry(unignored_parent_repository(output), output), '/docs/qq_docs/')
        self.assertEqual((self.root / '.gitignore').read_bytes(), b'/build/\r\n*.pyc\r\n/docs/qq_docs/\r\n')
        self.assertIsNone(unignored_parent_repository(output))
        output.mkdir(parents=True)
        self.git('init', '-q', cwd=output)
        self.assertIsNone(unignored_parent_repository(output))
        check_history_target(output, can_ignore_later=False)

    def test_git_preserves_user_files_and_staged_content(self) -> None:
        output = self.root / 'docs'
        output.mkdir()
        self.git('init', '-q', cwd=output)
        notes = output / 'notes.md'
        notes.write_bytes(b'staged\n')
        self.git('add', 'notes.md', cwd=output)
        notes.write_bytes(b'unstaged\n')
        (output / 'local.txt').write_bytes(b'local')
        markup = '<main class="page"><div class="theme-default-content"><h1>Doc</h1><img src="data:image/png;base64,iVBORw0KGgo="></div></main>'
        scope = DocumentScope()
        with patch.object(HttpClient, 'text', return_value=(markup, scope.base_url)):
            result = export_docs(output_dir=output)
        commit_history(output, result, scope.base_url)
        files = self.git('ls-tree', '-r', '--name-only', 'HEAD', cwd=output).splitlines()
        self.assertEqual(set(files), result.written)
        self.assertIn('index.md', files)
        self.assertTrue(any(path.startswith('_assets/') for path in files))
        self.assertEqual(self.git('show', ':notes.md', cwd=output), 'staged\n')
        self.assertEqual(notes.read_bytes(), b'unstaged\n')
        before = (output / '.git/index').read_bytes()
        (output / 'manifest.json').write_bytes(b'{}\n')
        self.assertIsNone(commit_history(output, result, scope.base_url))
        self.assertEqual((output / '.git/index').read_bytes(), before)
        self.assertEqual(self.git('rev-list', '--count', 'HEAD', cwd=output).strip(), '1')

    def test_failed_commit_preserves_index_and_retries_new_page(self) -> None:
        output = self.root / 'docs'
        base_url = DocumentScope().base_url
        markup = '<main class="page"><div class="theme-default-content"><h1>Doc</h1>{}</div></main>'
        with patch.object(HttpClient, 'text', return_value=(markup.format(''), base_url)):
            snapshot = commit_history(output, export_docs(output_dir=output), base_url)
        self.assertEqual(snapshot, self.git('log', '-1', '--format=%h %s', cwd=output).strip())
        head = self.git('rev-parse', 'HEAD', cwd=output)
        # A pending merge is refused up front; a locked branch ref fails at publication.
        blockers = (output / '.git/MERGE_HEAD', output / '.git' / (self.git('symbolic-ref', 'HEAD', cwd=output).strip() + '.lock'))
        index = output / '.git/index'
        updated = markup.format('<a href="new.html">New</a>')
        with patch.object(HttpClient, 'text', side_effect=lambda url: (updated, url)):
            for blocker in blockers:
                with self.subTest(blocker=blocker.name):
                    blocker.write_bytes(head.encode('ascii'))
                    result = export_docs(output_dir=output)
                    status = self.git('status', '--porcelain=v1', cwd=output)
                    before = index.read_bytes()
                    with self.assertRaises(RuntimeError):
                        commit_history(output, result, base_url)
                    self.assertEqual(index.read_bytes(), before)
                    self.assertEqual(self.git('status', '--porcelain=v1', cwd=output), status)
                    self.assertEqual(self.git('rev-parse', 'HEAD', cwd=output), head)
                    blocker.unlink()
            update = commit_history(output, export_docs(output_dir=output), base_url)
        self.assertEqual(update, self.git('log', '-1', '--format=%h %s', cwd=output).strip())
        self.assertIn('new.md', self.git('ls-tree', '--name-only', 'HEAD', cwd=output).splitlines())
        self.assertIn('(+1 ~1 -0 pages)', self.git('log', '-1', '--format=%s', cwd=output))
        self.assertEqual(self.git('status', '--porcelain=v1', cwd=output), '')

    def test_commits_only_page_or_image_changes(self):
        output = self.root / 'docs'
        (output / 'a').mkdir(parents=True)
        (output / 'a' / '页面.md').write_text('one\n', encoding='utf-8')
        (output / 'gone.md').write_text('old\n', encoding='utf-8')
        (output / 'manifest.json').write_text('{}\n', encoding='utf-8')
        self.assertIn('docs: snapshot official docs (2 pages)', self.commit(output))
        self.assertEqual(self.git('config', 'core.autocrlf', cwd=output).strip(), 'false')
        self.assertIsNone(self.commit(output))
        (output / 'manifest.json').write_text('{"errors": 1}\n', encoding='utf-8')
        self.assertIsNone(self.commit(output))
        (output / 'a' / '页面.md').write_text('two\n', encoding='utf-8')
        (output / 'gone.md').unlink()
        (output / 'new.md').write_text('new\n', encoding='utf-8')
        self.assertIn('docs: update official docs (+1 ~1 -1 pages)', self.commit(output, complete=False))
        message = self.git('log', '-1', '--format=%an%n%B', cwd=output)
        self.assertIn('BotQraft docs fetcher', message)
        self.assertIn('Export incomplete', message)
        self.assertIn('M a/页面.md', message)
        self.assertEqual(self.git('status', '--porcelain', cwd=output), '')


if __name__ == '__main__':
    unittest.main()
