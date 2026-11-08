"""Received-message logging uses original facts and obeys the live configuration."""
import io
import unittest

from botqraft.config import ConfigManager
from botqraft.event.event_dispatcher import EventDispatcher
from botqraft.runtime import Runtime


class ReceivedMessageLoggingTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime()
        self.runtime.config_manager = ConfigManager(self.runtime.logger, 'unused-logging-config.yml')
        self.runtime.logger.set_console_color(False)
        self.console = io.StringIO()
        self.runtime.logger.console_handler.setStream(self.console)
        self.dispatcher = EventDispatcher(self.runtime)

    def log_message(self, event_type, **fields):
        data = {'id': 'original-message', 'author': {'id': 'official-user', 'user_openid': 'route-only'},
                'content': 'hello', **fields}
        event = self.dispatcher.parser.parse({'op': 0, 't': event_type, 'd': data})
        self.dispatcher._log_received_message(event)
        return event

    def test_scene_and_official_identity_format(self):
        for event_type, scene in (('C2C_MESSAGE_CREATE', 'C2C'), ('GROUP_MESSAGE_CREATE', 'Group'),
                                  ('GROUP_AT_MESSAGE_CREATE', 'Group')):
            with self.subTest(event_type=event_type):
                self.console.seek(0)
                self.console.truncate()
                self.log_message(event_type, group_openid='group-conversation')
                output = self.console.getvalue()
                route = 'route-' if scene == 'C2C' else 'group-'
                self.assertIn(f'[{scene}:{route}] [User:offici] hello', output)
                self.assertNotIn('MSG-ID:', output)
                self.assertNotIn('original-message', output)
                self.assertNotIn('official-user', output)
                self.assertNotIn('route-only', output)

    def test_rich_body_parts_are_not_lost(self):
        self.log_message('C2C_MESSAGE_CREATE', content='plain', markdown={'content': '**bold**'},
                         attachments=[{'filename': 'photo.jpg', 'content_type': 'image/jpeg'}],
                         ark_data={'prompt': 'card'}, msg_elements=[{'content': 'quoted text'}])
        self.assertIn('plain|**bold**|[attachments] [{"filename":"photo.jpg","content_type":"image/jpeg"}]'
                      '|[ark_data] {"prompt":"card"}|[msg_elements] [{"content":"quoted text"}]', self.console.getvalue())

    def test_configuration_changes_disable_and_reenable_message_logging(self):
        self.runtime.config_manager.set_values({'log_received_messages': False})
        self.log_message('C2C_MESSAGE_CREATE', content='hidden-body')
        self.assertEqual(self.console.getvalue(), '')
        self.runtime.config_manager.set_values({'log_received_messages': True})
        self.log_message('C2C_MESSAGE_CREATE', content='visible-body')
        self.assertIn('visible-body', self.console.getvalue())
        self.assertNotIn('hidden-body', self.console.getvalue())

    def test_plugin_edits_do_not_rewrite_original_log_facts(self):
        event = self.dispatcher.parser.parse({'t': 'C2C_MESSAGE_CREATE', 'd': {
            'id': 'original-message', 'author': {'id': 'official-user'}, 'content': 'original-body'}})
        event.message_data.id = 'edited-message'
        event.message_data.author.id = 'edited-user'
        event.message_data.content = 'edited-body'
        event.data['content'] = 'edited-json-body'
        self.dispatcher._log_received_message(event)
        output = self.console.getvalue()
        self.assertIn('[C2C:-] [User:offici] original-body', output)
        self.assertNotIn('original-message', output)
        self.assertNotIn('edited-', output)

    def test_control_characters_cannot_forge_log_lines(self):
        self.log_message('C2C_MESSAGE_CREATE', id='message\nforged', author={'id': 'user\rforged'},
                         content='first\nsecond\t\x1b[31m')
        output = self.console.getvalue()
        self.assertEqual(len(output.splitlines()), 1)
        self.assertIn('[User:user\\rf] first\\nsecond\\t\\x1b[31m', output)
        self.assertNotIn('\x1b', output)

    def test_known_credentials_are_redacted_from_body(self):
        self.runtime.logger.secret_filter.add('sensitive-value')
        self.log_message('C2C_MESSAGE_CREATE', content='sensitive-value access_token=other-sensitive-value')
        output = self.console.getvalue()
        self.assertNotIn('sensitive-value', output)
        self.assertIn('<redacted>', output)

    def test_control_events_are_not_logged_as_messages(self):
        self.log_message('READY')
        self.assertEqual(self.console.getvalue(), '')

    def test_missing_identity_is_not_invented_from_route(self):
        self.log_message('C2C_MESSAGE_CREATE', author={'user_openid': 'route-only'}, content='')
        self.assertIn('[C2C:route-] [User:-] [empty]', self.console.getvalue())
        self.assertNotIn('route-only', self.console.getvalue())

    def test_user_identity_shortening_boundaries(self):
        for identity, displayed in (('A1B2C3D4E5F6', 'A1B2C3'), ('123456', '123456'),
                                    ('abc', 'abc'), ('', '-'), (None, '-')):
            with self.subTest(identity=identity):
                self.console.seek(0)
                self.console.truncate()
                self.log_message('C2C_MESSAGE_CREATE', author={'id': identity})
                self.assertIn(f'[User:{displayed}]', self.console.getvalue())

    def test_only_group_at_content_drops_leading_ascii_spaces(self):
        original = '   hello  world '
        for event_type in ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE'):
            with self.subTest(event_type=event_type):
                self.console.seek(0)
                self.console.truncate()
                event = self.log_message(event_type, content=original, msg_elements=[{'content': ' quoted '}])
                expected = 'hello  world ' if event_type == 'GROUP_AT_MESSAGE_CREATE' else original
                self.assertEqual(event.message_data.content, expected)
                self.assertEqual(event.raw_payload['d']['content'], original)
                self.assertEqual(event.data['content'], original)
                self.assertEqual(event.message_data.msg_elements[0].content, ' quoted ')
                self.assertIn(f'[User:offici] {expected}|[msg_elements]', self.console.getvalue())

    def test_group_at_does_not_strip_nonspace_whitespace_or_missing_content(self):
        for content, expected in ((' \ttext ', '\ttext '), (' \ntext ', '\ntext '), (' \u3000text ', '\u3000text '),
                                  ('   ', ''), ('', ''), (None, None)):
            with self.subTest(content=content):
                event = self.log_message('GROUP_AT_MESSAGE_CREATE', content=content)
                self.assertEqual(event.message_data.content, expected)
                self.assertEqual(event.raw_payload['d']['content'], content)

    def test_invalid_log_switch_is_rejected(self):
        for value in ('false', 0, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.runtime.config_manager.validate({'log_received_messages': value})


if __name__ == '__main__':
    unittest.main()
