"""Snapshot facts from an exported QQ docs tree into tests/fixtures/qq.

Run after re-exporting the official docs, then review the fixture diff:

    python tests/tools/extract_fixtures.py [QQ_DOCS_DIR]

QQ_DOCS_DIR defaults to ./qq_docs (git-ignored). Every fixture records its source URL and the
page's "Last updated" stamp.

- events/<event>.json: the event name and every example body of each event page.
- requests/<scene>_messages.json: the request-body fields of the send-message endpoints, the
  msg_type values they list and the events whose event_id may be replied to.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'tests' / 'fixtures' / 'qq'
SEND_PAGES = {'group': 'v2_groups_group_openid_messages.post.md', 'c2c': 'v2_users_user_openid_messages.post.md'}

_SOURCE = re.compile(r'^> Source: <(?P<url>[^>]+)>$', re.MULTILINE)
_UPDATED = re.compile(r'^> Last updated: (?P<stamp>.+)$', re.MULTILINE)
_NAME = re.compile(r'^\| 事件名 \| (?P<name>[A-Z0-9\\_]+) \|$', re.MULTILINE)
_EXAMPLES = re.compile(r'^### 事件示例$', re.MULTILINE)
_BLOCK = re.compile(r'^(?:\*\*(?P<label>[^*\n]+)\*\*\s*\n\s*)?```\w*\n(?P<body>.*?)^```$', re.MULTILINE | re.DOTALL)
_BODY = re.compile(r'^## 请求体\n\n\| 名称 \| 类型 \| 必填 \| 描述 \|\n\| --- \| --- \| --- \| --- \|\n(?P<rows>(?:\|.*\|\n)+)', re.MULTILINE)
_ROW = re.compile(r'^\| (?P<name>[^|]+?) \| (?P<type>[^|]+?) \| (?P<required>是|否) \| (?P<desc>.*) \|$')
_MSG_TYPES = re.compile(r'(\d+)=')
_REPLY_EVENTS = re.compile(r'支持事件：(?P<events>.+)$')


def _one(pattern: re.Pattern, text: str, page: Path, group: str) -> str:
    match = pattern.search(text)
    if match is None:
        raise ValueError('{}: missing {}'.format(page.name, group))
    return match[group]


def _origin(text: str, page: Path) -> dict:
    return {'source': _one(_SOURCE, text, page, 'url'), 'last_updated': _one(_UPDATED, text, page, 'stamp')}


def extract_event(page: Path) -> dict:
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
    return {**_origin(text, page), 'event': _one(_NAME, text, page, 'name').replace('\\', ''), 'examples': examples}


def _field_type(raw: str) -> str:
    if raw.startswith('[]'):
        return 'array'
    if raw.startswith('['):
        return 'object'
    if raw in ('integer', 'string', 'boolean'):
        return raw
    raise ValueError('unknown field type ' + raw)


def extract_send_request(page: Path) -> dict:
    text = page.read_text(encoding='utf8')
    fields, msg_types, reply_events = {}, None, None
    for line in _one(_BODY, text, page, 'rows').splitlines():
        row = _ROW.match(line)
        if row is None:
            raise ValueError('{}: unreadable request row {!r}'.format(page.name, line))
        name = row['name'].replace('\\', '')
        fields[name] = {'type': _field_type(row['type']), 'required': row['required'] == '是'}
        if name == 'msg_type':
            msg_types = sorted(int(value) for value in _MSG_TYPES.findall(row['desc']))
        elif name == 'event_id':
            events = _REPLY_EVENTS.search(row['desc'])
            reply_events = sorted(re.findall(r'"([A-Z0-9\\_]+)"', events['events'].replace('\\', ''))) if events else None
    if not msg_types or not reply_events:
        raise ValueError(page.name + ': missing msg_type values or event_id reply events')
    return {**_origin(text, page), 'fields': fields, 'msg_types': msg_types, 'event_id_events': reply_events}


def _write(directory: Path, fixtures: dict[str, dict]) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    for name, fixture in fixtures.items():
        (directory / (name + '.json')).write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + '\n',
                                                 encoding='utf8', newline='\n')
    for stale in {path.stem for path in directory.glob('*.json')} - set(fixtures):
        (directory / (stale + '.json')).unlink()
    return len(fixtures)


def main(argv: list[str]) -> int:
    docs = Path(argv[1]) if len(argv) > 1 else ROOT / 'qq_docs'
    event_pages = sorted((docs / 'api-reference' / 'event').glob('*.md'))
    if not event_pages:
        print('no event pages under ' + str(docs), file=sys.stderr)
        return 1
    events = {}
    for page in event_pages:
        fixture = extract_event(page)
        events[fixture['event'].lower()] = fixture
    requests = {scene + '_messages': extract_send_request(docs / 'api-reference' / 'api' / page)
                for scene, page in SEND_PAGES.items()}
    print('wrote {} event and {} request fixtures to {}'.format(
        _write(OUTPUT / 'events', events), _write(OUTPUT / 'requests', requests), OUTPUT.relative_to(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
