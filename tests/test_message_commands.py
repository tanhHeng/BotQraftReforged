"""Exercise incoming commands against real plugins, sources and local HTTP/WebSocket."""
import json
import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from aiohttp import WSMsgType, web
from ruamel.yaml import YAML
from mcdreforged.utils.string_utils import clean_minecraft_color_code

from botqraft.bootstrap import initialize_environment
from botqraft.runtime import Runtime
from botqraft.runtime_args import RuntimeArgs

# Synthetic official user ID; never copy IDs from local runtime data.
USER_ID = '0123456789ABCDEF0123456789ABCDEF'


class IncomingCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.replies = asyncio.Queue()
        self.connected = asyncio.Queue()
        self.panel_items = {}
        self.original_cwd = os.getcwd()
        self.directory = TemporaryDirectory(prefix='botqraft-command-test-')
        self.runtime = None
        app = web.Application()
        app.router.add_post('/app/getAppAccessToken', self.token)
        app.router.add_get('/v2/panels', self.panels)
        app.router.add_post('/v2/panels', self.create_panel)
        app.router.add_get('/gateway', self.discovery)
        app.router.add_get('/ws', self.websocket)
        app.router.add_post('/v2/groups/{conversation}/messages', self.reply)
        app.router.add_post('/v2/users/{conversation}/messages', self.reply)
        self.server = web.AppRunner(app)
        await self.server.setup()
        await web.TCPSite(self.server, '127.0.0.1', 0).start()
        self.base_url = 'http://127.0.0.1:{}'.format(self.server.addresses[0][1])
        self.addAsyncCleanup(self.cleanup_runtime)
        os.chdir(self.directory.name)
        args = RuntimeArgs()
        initialize_environment(args)
        yaml = YAML()
        with open('config.yml', encoding='utf8') as stream:
            config = yaml.load(stream)
        examples = Path(__file__).resolve().parents[1] / 'example_plugins'
        (Path('plugins') / 'echo.py').write_bytes((examples / 'echo.py').read_bytes())
        config.update(appid='local-command-app', secret='local-command-secret',
                      plugin_directories=['plugins'], disable_console_thread=True,
                      disable_console_color=True)
        with open('config.yml', 'w', encoding='utf8') as stream:
            yaml.dump(config, stream)
        self.runtime = Runtime(args)
        self.runtime.initialize_local()
        self.runtime.api_client._base_url = self.base_url
        await asyncio.to_thread(self.runtime.start)
        self.ws = await asyncio.wait_for(self.connected.get(), timeout=5)

    async def cleanup_runtime(self):
        try:
            if self.runtime is not None:
                await asyncio.to_thread(self.runtime.stop, interrupted=True)
                self.runtime.logger.unset_file()
        finally:
            os.chdir(self.original_cwd)
            await self.server.cleanup()
            self.directory.cleanup()

    async def token(self, request):
        return web.json_response({'access_token': 'local-command-token', 'expires_in': 3600})

    async def panels(self, request):
        return web.json_response({'records': [], 'is_end': True})

    async def create_panel(self, request):
        data = await request.json()
        self.panel_items[data['scope']] = data['panel']['items']
        return web.json_response({'panel_id': 'local-' + data['scope']})

    async def discovery(self, request):
        return web.json_response({'url': self.base_url.replace('http://', 'ws://') + '/ws'})

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({'op': 10, 'd': {'heartbeat_interval': 1000}})
        identify = await ws.receive_json()
        self.assertEqual(identify['op'], 2)
        await ws.send_json({'op': 0, 't': 'READY', 's': 1, 'd': {'user': {'id': 'local-bot'}}})
        await self.connected.put(ws)
        async for message in ws:
            if message.type == WSMsgType.TEXT and message.json().get('op') == 1:
                await ws.send_json({'op': 11})
        return ws

    async def reply(self, request):
        data = await request.json()
        await self.replies.put((request.path, data))
        return web.json_response({'id': 'sent-' + data['msg_id']})

    async def send_command(self, scene, content, message_id):
        author = {'id': USER_ID}
        author['member_openid' if scene == 'group' else 'user_openid'] = 'user-route'
        data = {'id': message_id, 'author': author, 'content': content,
                'timestamp': datetime.now(timezone.utc).isoformat()}
        if scene == 'group':
            data['group_openid'] = 'group-route'
        await self.ws.send_json({'op': 0, 't': 'GROUP_AT_MESSAGE_CREATE' if scene == 'group' else 'C2C_MESSAGE_CREATE',
                                 's': 2, 'd': data})
        return await asyncio.wait_for(self.replies.get(), timeout=5)

    async def test_group_at_spaces_and_unpadded_c2c_preserve_echo_arguments(self):
        for scene in ('group', 'c2c'):
            with self.subTest(scene=scene):
                message_id = 'incoming-' + scene
                command = '  /echo hello  world ' if scene == 'group' else '/echo hello  world '
                path, payload = await self.send_command(scene, command, message_id)
                kind, route = ('groups', 'group-route') if scene == 'group' else ('users', 'user-route')
                self.assertEqual(path, f'/v2/{kind}/{route}/messages')
                self.assertEqual(payload, {'msg_type': 0, 'content': 'hello  world ',
                                           'msg_id': message_id, 'msg_seq': 1})

    async def test_builtin_root_shows_version_and_input_help(self):
        for scene in ('group', 'c2c'):
            with self.subTest(scene=scene):
                command = ' /botqraft' if scene == 'group' else '/botqraft'
                _, payload = await self.send_command(scene, command, 'root-' + scene)
                self.assertEqual(payload['msg_type'], 2)
                content = payload['markdown']['content']
                self.assertIn('BotQraft', content)
                self.assertIn('<qqbot-cmd-input text="%2Fbotqraft" show="%2Fbotqraft" reference="false" />', content)
                self.assertIn('<qqbot-cmd-input text="%2Fecho" show="%2Fecho" reference="false" />', content)
                self.assertEqual(payload['msg_id'], 'root-' + scene)
                self.assertEqual(payload['msg_seq'], 1)
                self.assertEqual([item['name'] for item in self.panel_items[scene]], ['/botqraft', '/echo'])

    async def test_preference_still_works_without_a_separate_help_registration(self):
        identity = USER_ID
        for scene in ('group', 'c2c'):
            with self.subTest(scene=scene):
                await self.send_command(scene, '/botqraft pref language set en_us', 'set-' + scene)
                self.assertEqual(self.runtime.preference_manager.preferences[identity].language, 'en_us')
                _, payload = await self.send_command(scene, '/botqraft pref', 'pref-' + scene)
                self.assertIn('en_us', payload['content'])
                _, alias = await self.send_command(scene, '/botqraft preference', 'alias-' + scene)
                self.assertEqual(alias['content'], payload['content'])
                self.assertEqual(payload['msg_id'], 'pref-' + scene)
                self.assertEqual(payload['msg_seq'], 1)

    async def test_plugin_list_groups_states_in_one_recipient_language_reply(self):
        identity = USER_ID
        self.runtime.config_manager.set_values({'permission.super_admins': [identity]})
        self.runtime.on_config_changed()
        Path('plugins/disabled_sample.py.disabled').write_text(
            "PLUGIN_METADATA = {'id': 'disabled_sample', 'version': '1.0.0'}\n", encoding='utf8')
        Path('plugins/unloaded_sample.py').write_text(
            "PLUGIN_METADATA = {'id': 'unloaded_sample', 'version': '1.0.0'}\n", encoding='utf8')
        directory = Path('plugins/unloaded_directory')
        directory.mkdir()
        (directory / 'botqraft.plugin.json').write_text(json.dumps({
            'id': 'unloaded_directory', 'version': '1.0.0', 'entrypoint': 'unloaded_directory',
        }), encoding='utf8')
        loaded = list(self.runtime.plugin_manager.get_all_plugins())
        expected_loaded = {f'- {plugin.get_metadata().name} ({plugin.get_identifier()})' for plugin in loaded}
        self.assertTrue({'botqraft', 'python', 'echo'}.issubset({plugin.get_id() for plugin in loaded}))
        for language in ('en_us', 'zh_cn'):
            for scene in ('group', 'c2c'):
                with self.subTest(language=language, scene=scene):
                    await self.send_command(scene, '/botqraft pref language set ' + language, f'list-language-{language}-{scene}')
                    message_id = f'plugin-list-{language}-{scene}'
                    _, payload = await self.send_command(scene, '/botqraft plugin list', message_id)
                    lines = payload['content'].splitlines()
                    translator = self.runtime.translation_manager
                    loaded_header = clean_minecraft_color_code(translator.tr('mcdreforged.mcdr_command.list_plugin.info_loaded_plugin', len(loaded), language=language))
                    disabled_header = clean_minecraft_color_code(translator.tr('mcdreforged.mcdr_command.list_plugin.info_disabled_plugin', 1, language=language))
                    unloaded_header = clean_minecraft_color_code(translator.tr('mcdreforged.mcdr_command.list_plugin.info_not_loaded_plugin', 2, language=language))
                    self.assertEqual(lines[0], loaded_header)
                    disabled_index = lines.index(disabled_header)
                    unloaded_index = lines.index(unloaded_header)
                    self.assertEqual(set(lines[1:disabled_index]), expected_loaded)
                    self.assertEqual(lines[disabled_index + 1:unloaded_index], ['- disabled_sample.py.disabled'])
                    self.assertEqual(set(lines[unloaded_index + 1:]), {'- unloaded_sample.py', '- unloaded_directory'})
                    self.assertEqual(payload['msg_id'], message_id)
                    self.assertEqual(payload['msg_seq'], 1)
                    next_id = f'after-plugin-list-{language}-{scene}'
                    _, following = await self.send_command(scene, '/echo after-list', next_id)
                    self.assertEqual(following['msg_id'], next_id)
                    self.assertEqual(following['content'], 'after-list')
        self.assertIsNone(self.runtime.plugin_manager.get_plugin_from_id('disabled_sample'))
        self.assertIsNone(self.runtime.plugin_manager.get_plugin_from_id('unloaded_sample'))
        self.assertIsNone(self.runtime.plugin_manager.get_plugin_from_id('unloaded_directory'))

    async def test_other_message_events_keep_leading_spaces_without_running_commands(self):
        observer_path = Path('observer.py')
        # Commands run synchronously before message listeners, so the probe list is final once on_message fires.
        observer_path.write_text(
            "from threading import Event\n"
            "from botqraft.api.command import GreedyText, SimpleCommandBuilder\n"
            "PLUGIN_METADATA = {'id': 'command_observer', 'version': '1.0.0'}\n"
            "received = []\n"
            "invoked = []\n"
            "complete = Event()\n"
            "def on_load(server, prev_module):\n"
            "    builder = SimpleCommandBuilder()\n"
            "    builder.command('/probe', lambda source: invoked.append(None))\n"
            "    builder.command('/probe <text>', lambda source, context: invoked.append(context['text']))\n"
            "    builder.arg('text', GreedyText)\n"
            "    builder.register(server)\n"
            "def on_message(server, message):\n"
            "    received.append(message)\n"
            "    complete.set()\n", encoding='utf8')
        self.runtime.config_manager.set_values({'plugin_directories': [*self.runtime.config.plugin_directories, '.']})
        self.runtime.on_config_changed()
        await asyncio.to_thread(lambda: self.runtime.plugin_manager.load_plugin(observer_path).result(timeout=5))
        observer = self.runtime.plugin_manager.get_plugin_from_id('command_observer').entry_module_instance
        original = '  /probe unchanged  text '
        for event_type in ('GROUP_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE'):
            with self.subTest(event_type=event_type):
                observer.complete.clear()
                author = {'id': 'official-user', 'user_openid': 'user-route', 'member_openid': 'user-route'}
                data = {'id': event_type, 'author': author, 'content': original, 'group_openid': 'group-route',
                        'timestamp': datetime.now(timezone.utc).isoformat()}
                await self.ws.send_json({'op': 0, 't': event_type, 's': 3, 'd': data})
                self.assertTrue(await asyncio.to_thread(observer.complete.wait, 5), 'Message callback did not complete')
                event = observer.received[-1]
                self.assertEqual(event.message_data.content, original)
                self.assertEqual(event.raw_payload['d']['content'], original)
                self.assertEqual(observer.invoked, [], 'A padded non-AT message unexpectedly ran a command')
        observer.complete.clear()
        await self.ws.send_json({'op': 0, 't': 'C2C_MESSAGE_CREATE', 's': 4, 'd': {
            'id': 'unpadded-probe', 'author': {'id': 'official-user', 'user_openid': 'user-route'},
            'content': '/probe ran', 'timestamp': datetime.now(timezone.utc).isoformat()}})
        self.assertTrue(await asyncio.to_thread(observer.complete.wait, 5), 'Message callback did not complete')
        self.assertEqual(observer.invoked, ['ran'])

    async def test_raw_gateway_logs_preserve_received_whitespace_and_obey_switch(self):
        self.runtime.config_manager.set_values({'debug.raw_response': True})
        self.runtime.on_config_changed()
        _, reply = await self.send_command('group', ' /echo raw-body  ', 'raw-enabled-message')
        self.assertEqual(reply['content'], 'raw-body  ')
        self.runtime.config_manager.set_values({'debug.raw_response': False})
        self.runtime.on_config_changed()
        await self.send_command('group', ' /echo hidden-raw-body ', 'raw-disabled-message')
        await asyncio.to_thread(self.runtime.stop, interrupted=True)
        self.runtime.logger.file_handler.flush()
        logs = Path('logs/botqraft.log').read_text(encoding='utf8')
        gateway_bodies = [json.loads(line.partition('[Gateway] ')[2]) for line in logs.splitlines()
                          if 'Raw response [Gateway] ' in line]
        self.assertEqual([payload['d']['content'] for payload in gateway_bodies
                          if payload.get('t') == 'GROUP_AT_MESSAGE_CREATE'], [' /echo raw-body  '])
        raw_lines = '\n'.join(line for line in logs.splitlines() if 'Raw response ' in line)
        self.assertIn('raw-enabled-message', raw_lines)
        self.assertNotIn('raw-disabled-message', raw_lines)
        self.assertNotIn('local-command-token', raw_lines)


if __name__ == '__main__':
    unittest.main()
