"""Packed plugin naming and discovery."""
import json
import shutil

import pytest

from botqraft.cli.cli_entry import cli_dispatch
from botqraft.plugin.plugin_factory import is_disabled_plugin, is_plugin


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'source'
    (root / 'packed_probe').mkdir(parents=True)
    (root / 'packed_probe' / '__init__.py').write_text('')
    (root / 'botqraft.plugin.json').write_text(json.dumps(
        {'id': 'packed_probe', 'version': '1.0.0', 'name': 'Packed Probe', 'resources': ['note.txt']}))
    (root / 'note.txt').write_text('bundled')
    return root


@pytest.mark.parametrize(('options', 'filename'), [
    ([], 'PackedProbe-v1.0.0.botqraft'),
    (['-n', '{id}.pyz'], 'packed_probe.pyz'),
    (['-n', '{id}.mcdr'], 'packed_probe.mcdr.botqraft'),
])
async def test_packed_archive_loads(bot_factory, source, tmp_path, options, filename):
    output = tmp_path / 'packed'
    assert cli_dispatch(['pack', '-i', str(source), '-o', str(output), *options]) == 0
    assert [path.name for path in output.iterdir()] == [filename]

    bot = await bot_factory(plugins={'packed': output / filename})
    plugin, = bot.runtime.plugin_manager.get_regular_plugins()
    assert plugin.plugin_path.name == filename
    with plugin.server_interface.open_bundled_file('note.txt') as stream:
        assert stream.read() == b'bundled'


def test_mcdr_archives_are_not_botqraft_plugins(source, tmp_path):
    cli_dispatch(['pack', '-i', str(source), '-o', str(tmp_path), '-n', 'probe'])
    archive = tmp_path / 'probe.botqraft'
    foreign = shutil.copyfile(archive, tmp_path / 'probe.mcdr')
    disabled = shutil.copyfile(archive, tmp_path / 'probe.botqraft.disabled')
    assert (is_plugin(archive), is_disabled_plugin(disabled)) == (True, True)
    assert (is_plugin(foreign), is_disabled_plugin(foreign)) == (False, False)
