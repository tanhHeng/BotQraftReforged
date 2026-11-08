"""Raw response diagnostics preserve message whitespace without exposing credentials."""
import io
import json
import logging
import unittest

from aiohttp import web

from botqraft.config import ConfigManager
from botqraft.logging.logger import SecretFilter, log_raw_response
from botqraft.network.api_client import ApiClient
from botqraft.network.exception import PlatformError
from botqraft.runtime import Runtime


class RawResponseRedactionTests(unittest.TestCase):
    def test_nested_credentials_and_gateway_address_are_redacted(self):
        filter_ = SecretFilter()
        body = {'access_token': 'new-token-before-cache', 'nested': [{'token': 'nested-token',
                'session_id': 'private-session', 'clientSecret': 'private-secret'}],
                'url': 'wss://gateway.example/ws?ticket=private-ticket',
                'd': {'content': ' /echo exact  spaces ', 'message_scene': {
                    'ext': ['auth_token=private-event-token', 'msg_idx=reference-index']}}}
        rendered = filter_.sanitize_response(json.dumps(body))
        redacted = json.loads(rendered)
        self.assertEqual(redacted['d']['content'], ' /echo exact  spaces ')
        self.assertEqual(redacted['d']['message_scene']['ext'], ['auth_token=<redacted>', 'msg_idx=reference-index'])
        for private in ('new-token-before-cache', 'nested-token', 'private-session', 'private-secret',
                        'private-ticket', 'private-event-token'):
            self.assertNotIn(private, rendered)
        self.assertEqual(redacted['access_token'], '<redacted>')
        self.assertEqual(body['access_token'], 'new-token-before-cache')

    def test_non_json_and_control_characters_are_safe(self):
        filter_ = SecretFilter()
        filter_.add('known-secret')
        rendered = filter_.sanitize_response(b'failed\nsecret=unknown-secret known-secret \x1b[31m')
        self.assertNotIn('unknown-secret', rendered)
        self.assertNotIn('known-secret', rendered)
        self.assertNotIn('\x1b', rendered)
        self.assertEqual(len(rendered.splitlines()), 1)
        self.assertIn('failed\n', json.loads(rendered))

    def test_all_debug_does_not_implicitly_enable_raw_bodies(self):
        runtime = Runtime()
        runtime.config_manager = ConfigManager(runtime.logger, 'unused-raw-test-config.yml')
        runtime.config_manager.set_values({'debug.all': True, 'debug.raw_response': False})
        runtime.logger.setLevel(logging.DEBUG)
        console = io.StringIO()
        runtime.logger.console_handler.setStream(console)
        log_raw_response(runtime, 'Gateway', '{"d":{"content":"private-chat"}}')
        self.assertEqual(console.getvalue(), '')

    def test_raw_debug_switch_is_type_checked(self):
        runtime = Runtime()
        manager = ConfigManager(runtime.logger, 'unused-raw-test-config.yml')
        for value in ('true', 1, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                manager.validate({'debug': {'raw_response': value}})


class RawHttpResponseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway_response = {'url': 'wss://local-gateway.example/ws?ticket=private-ticket'}
        app = web.Application()
        app.router.add_post('/app/getAppAccessToken', self.token)
        app.router.add_get('/gateway', self.gateway)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, '127.0.0.1', 0).start()
        self.runtime = Runtime()
        self.runtime.config_manager = ConfigManager(self.runtime.logger, 'unused-raw-http-config.yml')
        self.runtime.config_manager.set_values({'debug.raw_response': True})
        self.runtime.logger.setLevel(logging.DEBUG)
        self.runtime.logger.set_debug_options(self.runtime.get_config().debug)
        self.console = io.StringIO()
        self.runtime.logger.console_handler.setStream(self.console)
        self.client = ApiClient(self.runtime)
        self.client._base_url = 'http://127.0.0.1:{}'.format(self.runner.addresses[0][1])
        await self.client.start()

    async def asyncTearDown(self):
        await self.client.close()
        await self.runner.cleanup()
        self.runtime.logger.set_debug_options({})

    async def token(self, request):
        return web.json_response({'access_token': 'brand-new-http-token', 'expires_in': 3600})

    async def gateway(self, request):
        if isinstance(self.gateway_response, str):
            return web.Response(text=self.gateway_response)
        return web.json_response(self.gateway_response)

    async def test_http_response_diagnostics_redact_before_token_is_cached(self):
        self.assertEqual(await self.client.get_gateway(), self.gateway_response['url'])
        logs = self.console.getvalue()
        self.assertIn('[HTTP]', logs)
        self.assertIn('[http_code:200]', logs)
        self.assertIn('"expires_in":3600', logs)
        self.assertNotIn('brand-new-http-token', logs)
        self.assertNotIn('private-ticket', logs)
        self.assertEqual(self.client.token_provider._token, 'brand-new-http-token')

    async def test_malformed_http_response_still_logs_safe_body(self):
        self.gateway_response = 'not-json auth_token=private-error-token'
        with self.assertRaises(PlatformError) as raised:
            await self.client.get_gateway()
        self.assertEqual(raised.exception.http_code, 200)
        logs = self.console.getvalue()
        self.assertIn('not-json', logs)
        self.assertNotIn('private-error-token', logs)


if __name__ == '__main__':
    unittest.main()
