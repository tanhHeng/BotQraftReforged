"""Git integration for an export directory: ignore rules of the enclosing repository and the export's own history."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from botqraft.official_docs.exporter import ExportResult

# Machine-made commits use a fixed identity, so they never depend on (or impersonate) the user's Git config.
_IDENTITY = {
    'GIT_AUTHOR_NAME': 'BotQraft docs fetcher', 'GIT_AUTHOR_EMAIL': 'docs-fetcher@botqraft.invalid',
    'GIT_COMMITTER_NAME': 'BotQraft docs fetcher', 'GIT_COMMITTER_EMAIL': 'docs-fetcher@botqraft.invalid',
}
_SUMMARY_FILES = {'README.md', 'manifest.json'}
_LISTED_CHANGES = 100


def _git(*args: str, cwd: Path, stdin: str | None = None, check: bool = True,
         index: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **_IDENTITY}
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    process = subprocess.run(
        ['git', '-c', 'core.quotepath=false', *args], cwd=cwd, input=stdin, capture_output=True,
        text=True, encoding='utf-8', env=env,
    )
    if check and process.returncode != 0:
        raise RuntimeError('git {} failed: {}'.format(args[0], (process.stderr or process.stdout).strip()))
    return process


def unignored_parent_repository(output: Path) -> Path | None:
    """Find the enclosing Git work tree that would track the output directory.

    :param output: Export output directory; it may not exist yet, and may already be its own repository.
    :return: Top level of the enclosing work tree when it does not ignore the directory; None when Git is
        missing, the directory is outside any work tree, or the work tree already ignores it.
    """
    if shutil.which('git') is None:
        return None
    target = output.resolve()
    # Start above the target: once --git has run, the target is a repository of its own.
    anchor = target.parent
    while not anchor.exists():
        anchor = anchor.parent
    toplevel = _git('rev-parse', '--show-toplevel', cwd=anchor, check=False)
    if toplevel.returncode != 0:
        return None
    if _git('check-ignore', '-q', target.as_posix() + '/', cwd=anchor, check=False).returncode == 0:
        return None
    return Path(toplevel.stdout.strip())


def ignore_entry(root: Path, output: Path) -> str:
    """Return the root-anchored ``.gitignore`` pattern for the output directory, such as ``/qq_docs/``.

    :param root: Work tree top level.
    :param output: Export output directory inside ``root``.
    :return: Pattern matching exactly that directory.
    """
    # os.path.relpath compares drive letters case-insensitively on Windows; Git reports them in upper case.
    return '/' + Path(os.path.relpath(output.resolve(), root)).as_posix() + '/'


def add_ignore_entry(root: Path, output: Path) -> str:
    """Append the output directory to the work tree's root ``.gitignore``, keeping its line endings.

    :param root: Work tree top level containing ``.gitignore``.
    :param output: Export output directory inside ``root``.
    :return: The appended pattern.
    """
    entry = ignore_entry(root, output)
    path = root / '.gitignore'
    content = path.read_bytes()
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    if content and not content.endswith(b'\n'):
        content += newline
    path.write_bytes(content + entry.encode('utf-8') + newline)
    return entry


def check_history_target(output: Path, *, can_ignore_later: bool) -> None:
    """Fail before fetching when the output directory cannot safely hold its own repository.

    A repository inside another work tree is only allowed when that work tree ignores the directory;
    otherwise the outer repository would pick it up as an embedded repository.

    :param output: Export output directory; it may not exist yet.
    :param can_ignore_later: Whether the caller will offer to add the directory to the root ``.gitignore``
        after fetching; the check then only fails when that file does not exist.
    :raises RuntimeError: Git is not installed, or the directory is inside a work tree that does not ignore it
        and cannot be ignored later.
    """
    if shutil.which('git') is None:
        raise RuntimeError('--git needs the git executable on PATH')
    root = unignored_parent_repository(output)
    if root is not None and not (can_ignore_later and (root / '.gitignore').is_file()):
        raise RuntimeError('{} is inside the Git work tree {} but not ignored; add it to that .gitignore before using --git'.format(output, root))


def _export_changes(output: Path, result: ExportResult) -> list[tuple[str, str]]:
    # Porcelain v1 distinguishes index changes from worktree changes, including on an unborn branch.
    status = _git('--no-optional-locks', 'status', '--porcelain=v1', '-z', '--no-renames',
                  '--untracked-files=all', cwd=output).stdout
    removed = set(result.removed)
    changes: list[tuple[str, str]] = []
    for entry in status.split('\0'):
        if not entry:
            continue
        path = entry[3:]
        if path not in result.written and path not in removed:
            continue
        if entry[:2] == '??':
            if path in result.written:
                changes.append(('A', path))
        elif entry[0] != ' ':
            raise RuntimeError('Export path already has staged changes: {}'.format(path))
        elif entry[1] == 'D' and path in removed:
            changes.append(('D', path))
        elif entry[1] == 'M' and path in result.written:
            changes.append(('M', path))
    return changes


def commit_history(output: Path, result: ExportResult, base_url: str) -> str | None:
    """Commit the exported directory when any page or image changed, creating the repository on first use.

    Changes to only ``README.md`` and ``manifest.json`` (for example a transient fetch error) are not committed.

    :param output: Export output directory.
    :param result: Result of the export just written to ``output``.
    :param base_url: Crawled documentation directory, recorded in the commit message.
    :return: Short hash and subject of the new commit, or None when nothing changed.
    :raises RuntimeError: A Git command failed before the commit was published, leaving HEAD and the index unchanged,
        or the commit was published but the index could not be replaced; the message names the commit.
    """
    if not (output / '.git').exists():
        _git('init', '-q', cwd=output)
        # The exporter writes LF files; keep them byte-identical on Windows.
        _git('config', 'core.autocrlf', 'false', cwd=output)
    first = _git('rev-parse', '--verify', '-q', 'HEAD', cwd=output, check=False).returncode != 0
    pending = _export_changes(output, result)
    changes = [(status, path) for status, path in pending if path not in _SUMMARY_FILES]
    if not changes:
        return None
    pages = [(status, path) for status, path in changes if path.endswith('.md')]
    counts = {status: sum(1 for item, _ in pages if item == status) for status in 'AMD'}
    if first:
        subject = 'docs: snapshot official docs ({} pages)'.format(counts['A'])
    else:
        subject = 'docs: update official docs (+{} ~{} -{} pages)'.format(counts['A'], counts['M'], counts['D'])
    body = ['Source: {}'.format(base_url),
            'Discovered {} documents, exported {}, {} errors.'.format(result.discovered, result.exported, len(result.errors))]
    if not result.complete:
        body.append('Export incomplete; see manifest.json for the errors.')
    if not first:
        body.append('')
        body.extend('{} {}'.format(status, path) for status, path in changes[:_LISTED_CHANGES])
        if len(changes) > _LISTED_CHANGES:
            body.append('... and {} more'.format(len(changes) - _LISTED_CHANGES))
    # commit-tree bypasses the merge check that git commit performs.
    if _git('rev-parse', '-q', '--verify', 'MERGE_HEAD', cwd=output, check=False).returncode == 0:
        raise RuntimeError('A merge is in progress in {}; finish or abort it before committing'.format(output))
    paths = ''.join(path + '\0' for _, path in pending)
    index = output / _git('rev-parse', '--git-path', 'index', cwd=output).stdout.rstrip('\n')
    lock = index.with_name(index.name + '.lock')
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as error:
        raise RuntimeError('Git index is locked: {}'.format(lock)) from error
    try:
        # Build the commit and the next index in private files while holding Git's index lock.
        # update-ref is the only publication step, so earlier failures leave the repository unchanged.
        with tempfile.TemporaryDirectory(dir=index.parent) as directory:
            tree_index = Path(directory).absolute() / 'tree'
            next_index = Path(directory).absolute() / 'index'
            if not first:
                _git('read-tree', 'HEAD', cwd=output, index=tree_index)
            _git('update-index', '--add', '--remove', '-z', '--stdin', cwd=output, stdin=paths, index=tree_index)
            tree = _git('write-tree', cwd=output, index=tree_index).stdout.strip()
            parent = () if first else ('-p', 'HEAD')
            commit = _git('-c', 'commit.gpgsign=false', 'commit-tree', tree, *parent, '-m', subject,
                          '-m', '\n'.join(body), cwd=output).stdout.strip()
            short = _git('rev-parse', '--short', commit, cwd=output).stdout.strip()
            if index.exists():
                # Keep the index mtime: Git compares it with file mtimes to detect same-tick edits.
                shutil.copy2(index, next_index)
            _git('update-index', '--add', '--remove', '-z', '--stdin', cwd=output, stdin=paths, index=next_index)
            old_head = '' if first else _git('rev-parse', 'HEAD', cwd=output).stdout.strip()
            _git('update-ref', '-m', 'commit: ' + subject, 'HEAD', commit, old_head, cwd=output)
            try:
                next_index.replace(index)
            except OSError as error:
                raise RuntimeError('Committed {} but could not update the Git index ({}); run "git reset -q" in {} '
                                   'to resync it, which also unstages other staged files'.format(short, error, output)) from error
    finally:
        lock.unlink()
    return '{} {}'.format(short, subject)
