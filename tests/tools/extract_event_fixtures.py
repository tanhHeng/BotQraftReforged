"""Snapshot the event examples in an exported QQ docs tree into tests/fixtures/qq/events.

Run after re-exporting the official docs, then review the fixture diff:

    python tests/tools/extract_event_fixtures.py [QQ_DOCS_DIR]

QQ_DOCS_DIR defaults to ./qq_docs (git-ignored). Each event page becomes one JSON file holding
its source URL, the page's "Last updated" stamp, the event name and every example body.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'tests' / 'fixtures' / 'qq' / 'events'

_SOURCE = re.compile(r'^> Source: <(?P<url>[^>]+)>$', re.MULTILINE)
_UPDATED = re.compile(r'^> Last updated: (?P<stamp>.+)$', re.MULTILINE)
_NAME = re.compile(r'^\| 事件名 \| (?P<name>[A-Z0-9\\_]+) \|$', re.MULTILINE)
_EXAMPLES = re.compile(r'^### 事件示例$', re.MULTILINE)
_BLOCK = re.compile(r'^(?:\*\*(?P<label>[^*\n]+)\*\*\s*\n\s*)?```\w*\n(?P<body>.*?)^```$', re.MULTILINE | re.DOTALL)


def _one(pattern: re.Pattern, text: str, page: Path, group: str) -> str:
    match = pattern.search(text)
    if match is None:
        raise ValueError('{}: missing {}'.format(page.name, group))
    return match[group]


def extract(page: Path) -> dict:
    text = page.read_text(encoding='utf8')
    heading = _EXAMPLES.search(text)
    if heading is None:
        raise ValueError(page.name + ': missing event example section')
    examples = []
    for block in _BLOCK.finditer(text, heading.end()):
        body = json.loads(block['body'])
        if not isinstance(body, dict):
            raise ValueError(page.name + ': example is not a JSON object')
        examples.append({'label': block['label'], 'data': body})
    if not examples:
        raise ValueError(page.name + ': no examples')
    return {'source': _one(_SOURCE, text, page, 'url'), 'last_updated': _one(_UPDATED, text, page, 'stamp'),
            'event': _one(_NAME, text, page, 'name').replace('\\', ''), 'examples': examples}


def main(argv: list[str]) -> int:
    docs = Path(argv[1]) if len(argv) > 1 else ROOT / 'qq_docs'
    pages = sorted((docs / 'api-reference' / 'event').glob('*.md'))
    if not pages:
        print('no event pages under ' + str(docs), file=sys.stderr)
        return 1
    OUTPUT.mkdir(parents=True, exist_ok=True)
    written = set()
    for page in pages:
        fixture = extract(page)
        target = OUTPUT / (fixture['event'].lower() + '.json')
        target.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + '\n', encoding='utf8', newline='\n')
        written.add(target)
    for stale in set(OUTPUT.glob('*.json')) - written:
        stale.unlink()
    print('wrote {} event fixtures to {}'.format(len(written), OUTPUT.relative_to(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
