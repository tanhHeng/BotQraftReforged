"""Keep docs/api-reference complete: every public export, signature, model field and enum value."""
import enum
import importlib
import inspect
import re
from pathlib import Path

import pytest

from botqraft.api.event import PluginEvents
from botqraft.api.types import QQPluginServerInterface
from botqraft.plugin.si.qq_server_interface_mixin import ServerInterfaceMixin
from botqraft.utils.serializer import QQSerializable

REFERENCE = Path(__file__).resolve().parents[1] / 'docs' / 'api-reference'
MODULES = ('command', 'decorator', 'event', 'exception', 'qtext', 'types', 'utils')
EXPORTS = {module: importlib.import_module('botqraft.api.' + module).__all__ for module in MODULES}
# BotQraft's own exports need full entries; MCDR's are only listed in the index and link to its documentation.
OWN = {name: value for module, names in EXPORTS.items() for name in names
       if not inspect.ismodule(value := getattr(importlib.import_module('botqraft.api.' + module), name))
       and value.__module__.startswith('botqraft')}
# Constructed by plugins, so their constructors are part of the contract.
CONSTRUCTED = [name for name in EXPORTS['qtext'] if inspect.isclass(OWN[name]) and not issubclass(OWN[name], enum.Enum)
               and name not in ('QKeyboardBase', 'QQTranslationText')] + ['Group', 'C2C']


def _parse(path):
    """Split a page into {heading: section text}; a section includes its subsections."""
    lines, headings, fenced = path.read_text(encoding='utf-8').splitlines(), [], False
    for number, line in enumerate(lines):
        fenced ^= line.startswith('```')
        if not fenced and (match := re.match(r'(#+) (.+)', line)):
            headings.append((number, len(match[1]), match[2].strip()))
    sections = {}
    for index, (start, level, title) in enumerate(headings):
        end = next((number for number, other, _ in headings[index + 1:] if other <= level), len(lines))
        sections[title] = '\n'.join(lines[start:end])
    return sections


PAGES = {path.stem: _parse(path) for path in REFERENCE.glob('*.md')}


def _find(title):
    # server.tr and server.rtr share their names with the module-level functions.
    found = [(sections[title], page) for page, sections in PAGES.items()
             if title in sections and not (page == 'server-interface' and hasattr(ServerInterfaceMixin, title))]
    assert len(found) == 1, f'{title} needs exactly one heading in docs/api-reference, found {[page for _, page in found]}'
    return found[0][0]


class _Shown:
    def __init__(self, value):
        self.value = value

    def __repr__(self):
        return f'{type(self.value).__name__}.{self.value.name}' if isinstance(self.value, enum.Enum) else repr(self.value)


def _signature(function, *, skip=0):
    signature = inspect.signature(function)
    parameters = [parameter.replace(annotation=parameter.empty, default=parameter.default if parameter.default is parameter.empty
                                    else _Shown(parameter.default)) for parameter in list(signature.parameters.values())[skip:]]
    # Dropping self may leave a leading "/", which plugin code never sees.
    return str(inspect.Signature(parameters)).replace('(/, ', '(')


def _member(name, value):
    if isinstance(value, property):
        return name
    if isinstance(value, staticmethod):
        return name + _signature(value.__func__)
    return name + _signature(getattr(value, '__func__', value), skip=1)


def _code_lines(section):
    return [line.strip() for block in re.findall(r'^```python\n(.*?)^```', section, re.M | re.S) for line in block.splitlines()]


def _assert_line(section, expected, owner):
    assert any(line == expected or line.endswith('.' + expected) for line in _code_lines(section)), \
        f'{owner}: missing or outdated signature {expected!r}'


def _table(section):
    return {match[1]: line for line in section.splitlines() if (match := re.match(r'\| `(\w+)`', line))}


@pytest.mark.parametrize('module', MODULES)
def test_index_lists_every_export(module) -> None:
    section = PAGES['index'][f'botqraft.api.{module}']
    listed = set(re.findall(r'^\| \[?`(\w+)`', section, re.M))
    assert listed == set(EXPORTS[module])


@pytest.mark.parametrize('name', sorted(OWN))
def test_own_export_is_documented(name) -> None:
    value = OWN[name]
    section = _find(name)
    if not inspect.isclass(value):
        return _assert_line(section, name + _signature(value), name)
    if name in CONSTRUCTED:
        _assert_line(section, name + _signature(value), name)
    if issubclass(value, enum.Enum):
        rows = _table(section)
        assert set(rows) == set(value.__members__)
        assert all(f'`{member.value}`' in rows[member.name] for member in value)
        return
    if issubclass(value, QQSerializable):
        assert set(_table(section)) == set(inspect.get_annotations(value)) - {'_enum_fields'}
    if issubclass(value, ServerInterfaceMixin):
        return
    for owner in value.__mro__:
        if not owner.__module__.startswith('botqraft'):
            continue
        for method, implementation in vars(owner).items():
            if method.startswith('_') or not (inspect.isfunction(implementation)
                                              or isinstance(implementation, (property, classmethod, staticmethod))):
                continue
            expected = _member(method, implementation)
            # An override that keeps the signature is covered by the entry of its documented base.
            if any(base.__name__ in OWN and method in vars(base) and _member(method, vars(base)[method]) == expected
                   for base in value.__mro__[1:]):
                continue
            # Shared methods of unexported bases are described once, under the common rules of a page.
            scope = section if owner is value else '\n'.join(text for sections in PAGES.values() for text in sections.values())
            _assert_line(scope, expected, name)


def test_server_interface_methods() -> None:
    page = PAGES['server-interface']
    unsupported = page['不支持的 MCDR 方法']
    for name in dir(QQPluginServerInterface):
        if name.startswith('_'):
            continue
        implementation = vars(ServerInterfaceMixin).get(name)
        if implementation is None:
            # Inherited host operations reach MCDR internals that BotQraft lacks, so they must be overridden.
            assert name in page or name == 'MCDR', f'{name} is inherited: document it or mark it unsupported'
        elif implementation is ServerInterfaceMixin._unsupported or name == 'get_plugin_command_source':
            assert f'`{name}`' in unsupported, name
        else:
            assert name in page, f'{name} needs a heading'
            _assert_line(page[name], _member(name, implementation), name)


def test_plugin_events() -> None:
    rows = _table(_find('PluginEvents'))
    events = {name: event for name, event in vars(PluginEvents).items() if event in PluginEvents.get_event_list()}
    assert set(rows) == set(events)
    assert all(f'`{event.id}`' in rows[name] and f'`{event.default_method_name}`' in rows[name] for name, event in events.items())

