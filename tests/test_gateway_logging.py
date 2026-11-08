"""Check gateway log state ordering and credential safety through local HTTP/WebSocket endpoints."""
import asyncio
from contextlib import asynccontextmanager
import logging
from types import SimpleNamespace
import unittest

from aiohttp import WSMsgType, web

from botqraft.config import ConfigManager
from botqraft.logging.logger import SecretFilter
from botqraft.network.api_client import ApiClient
from botqraft.network.exception import GatewayError
from botqraft.network.gateway_client import GatewayClient, GatewayState
from botqraft.network.network_loop import NetworkLoop
from botqraft.runtime import Runtime


class StateLogHandler(logging.Handler):
    def __init__(self, runtime):
        super().__init__()
        self.runtime = runtime
        self.records = []

    def emit(self, record):
        # Leave this handler unfiltered: logging calls themselves must never expose raw credentials.
        self.records.append((record.levelno, self.runtime.gateway.state,
                             self.runtime.api_client.token_provider._token, record.getMessage()))


class GatewayLoggingTests(unittest.IsolatedAsyncioTestCase):
    SECRET = 'local-gateway-client-secret'
    QUERY_TOKEN = 'local-gateway-query-credential'
    SESSION_ID = 'local-gateway-session-private'

    async def asyncSetUp(self):
        self.token_requests = []
        self.tokens = []
        self.scenario = None
        app = web.Application()
        app.router.add_post('/app/getAppAccessToken', self.token)
        app.router.add_get('/gateway', self.discovery)
        app.router.add_get('/ws', self.websocket)
        self.server = web.AppRunner(app)
        await self.server.setup()
        await web.TCPSite(self.server, '127.0.0.1', 0).start()
        self.base_url = 'http://127.0.0.1:{}'.format(self.server.addresses[0][1])
        self.ws_url = self.base_url.replace('http://', 'ws://') + '/ws?ticket=' + self.QUERY_TOKEN

    async def asyncTearDown(self):
        await self.server.cleanup()

    async def token(self, request):
        self.token_requests.append(await request.json())
        token = 'local-gateway-access-token-{}'.format(len(self.token_requests))
        self.tokens.append(token)
        return web.json_response({'access_token': token, 'expires_in': 3600})

    async def discovery(self, request):
        self.scenario.authorization = request.headers.get('Authorization')
        return web.json_response({'url': self.ws_url})

    async def websocket(self, request):
        scenario = self.scenario
        scenario.query = dict(request.query)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        try:
            await ws.send_json({'op': 10, 'd': {'heartbeat_interval': 60000}})
            scenario.identify = await ws.receive_json()
            scenario.identified.set()
            await scenario.release.wait()
            if scenario.rejection == 'op9':
                await ws.send_json({'op': 9, 'd': False})
            elif scenario.rejection is not None:
                await ws.close(code=scenario.rejection, message=self.SECRET.encode())
                return ws
            else:
                await ws.send_json({'op': 0, 't': 'READY', 's': 1,
                                    'd': {'session_id': self.SESSION_ID, 'user': {'id': 'local-bot'}}})
            async for message in ws:
                if message.type == WSMsgType.TEXT and message.json().get('op') == 1:
                    await ws.send_json({'op': 11, 'd': None})
        finally:
            scenario.disconnected.set()
        return ws

    @asynccontextmanager
    async def client(self, received_enabled=False, rejection=None, start_gateway=True):
        self.scenario = SimpleNamespace(rejection=rejection, identified=asyncio.Event(),
                                        release=asyncio.Event(), disconnected=asyncio.Event(),
                                        identify=None, query=None, authorization=None)
        logger = logging.Logger('local-gateway-test', logging.INFO)
        logger.secret_filter = SecretFilter()
        runtime = Runtime(logger=logger)
        runtime.config_manager = ConfigManager(logger, 'unused-gateway-test-config.yml')
        config = runtime.get_config()
        config.appid = 'local-gateway-app'
        config.secret = self.SECRET
        config.log_received_messages = received_enabled
        runtime.network_loop = NetworkLoop(runtime)
        runtime.api_client = ApiClient(runtime)
        runtime.api_client._base_url = self.base_url
        runtime.gateway = GatewayClient(runtime)
        payloads = []
        runtime.event_dispatcher = SimpleNamespace(submit_payload=payloads.append)
        handler = StateLogHandler(runtime)
        logger.addHandler(handler)
        runtime.network_loop.start()
        start = None
        try:
            await self.call(runtime, runtime.api_client.start())
            if start_gateway:
                start = runtime.network_loop.submit(runtime.gateway.start(), operation='gateway test start')
            yield SimpleNamespace(runtime=runtime, handler=handler, start=start,
                                  scenario=self.scenario, payloads=payloads)
        finally:
            self.scenario.release.set()
            try:
                await self.call(runtime, runtime.gateway.close())
                if start is not None:
                    try:
                        await asyncio.wrap_future(start)
                    except (GatewayError, asyncio.CancelledError):
                        pass
            finally:
                try:
                    await self.call(runtime, runtime.api_client.close())
                finally:
                    runtime.network_loop.stop()
                    logger.removeHandler(handler)

    async def call(self, runtime, coroutine):
        return await asyncio.wrap_future(runtime.network_loop.submit(coroutine, operation='gateway test'))

    async def wait_for_state(self, gateway, state):
        async def wait():
            while gateway.state != state:
                await asyncio.sleep(0.01)
        await asyncio.wait_for(wait(), timeout=2)

    def info_states(self, records):
        states = []
        for level, state, _, _ in records:
            if level == logging.INFO and (not states or states[-1] != state):
                states.append(state)
        return states

    def assert_safe(self, records):
        messages = '\n'.join(record[3] for record in records)
        for private in (self.SECRET, self.QUERY_TOKEN, self.SESSION_ID, self.ws_url, *self.tokens):
            self.assertNotIn(private, messages)
        self.assertNotIn('QQBot ', messages)
        self.assertNotIn('clientSecret', messages)

    async def test_ready_and_stop_logs_are_independent_of_received_switch(self):
        for enabled in (False, True):
            with self.subTest(log_received_messages=enabled):
                async with self.client(received_enabled=enabled) as client:
                    await asyncio.wait_for(client.scenario.identified.wait(), timeout=2)
                    self.assertEqual(client.runtime.gateway.state, GatewayState.IDENTIFYING)
                    self.assertNotIn(GatewayState.READY, self.info_states(client.handler.records))
                    self.assertFalse(client.start.done())
                    self.assertEqual(client.scenario.identify['op'], 2)
                    self.assertEqual(client.scenario.identify['d']['token'], 'QQBot ' + self.tokens[-1])
                    self.assertEqual(client.scenario.identify['d']['intents'],
                                     client.runtime.get_config().gateway.intent_mask)
                    self.assertEqual(client.scenario.query, {'ticket': self.QUERY_TOKEN})
                    client.scenario.release.set()
                    await asyncio.wait_for(asyncio.wrap_future(client.start), timeout=2)
                    self.assertTrue(client.runtime.gateway.is_ready())
                    self.assertEqual(client.runtime.bot_user_id, 'local-bot')
                    self.assertEqual([payload['t'] for payload in client.payloads], ['READY'])
                    await self.call(client.runtime, client.runtime.gateway.close())
                    await asyncio.wait_for(client.scenario.disconnected.wait(), timeout=2)
                    self.assertEqual(client.runtime.gateway.state, GatewayState.STOPPED)
                    self.assertEqual([record for record in client.handler.records
                                      if record[0] >= logging.WARNING], [])
                    self.assert_safe(client.handler.records)

    async def test_invalid_session_never_logs_ready_and_reports_failure_once(self):
        async with self.client(rejection='op9') as client:
            await asyncio.wait_for(client.scenario.identified.wait(), timeout=2)
            client.scenario.release.set()
            with self.assertRaises(GatewayError) as raised:
                await asyncio.wait_for(asyncio.wrap_future(client.start), timeout=2)
            self.assertFalse(raised.exception.recoverable)
            self.assertEqual(client.runtime.gateway.state, GatewayState.FAILED)
            self.assertFalse(client.runtime.gateway.is_ready())
            self.assertEqual(client.payloads, [])
            self.assertNotIn(GatewayState.READY, self.info_states(client.handler.records))
            self.assertEqual(sum(record[0] >= logging.WARNING for record in client.handler.records), 1)
            self.assert_safe(client.handler.records)

    async def test_unrecognized_close_codes_do_not_change_recovery(self):
        for close_code in (4003, 4004):
            with self.subTest(close_code=close_code):
                async with self.client(rejection=close_code) as client:
                    await asyncio.wait_for(client.scenario.identified.wait(), timeout=2)
                    client.scenario.release.set()
                    await self.wait_for_state(client.runtime.gateway, GatewayState.OFFLINE)
                    self.assertFalse(client.start.done())
                    self.assertFalse(client.runtime.gateway.is_ready())
                    self.assertEqual(client.payloads, [])
                    self.assertNotIn(GatewayState.READY, self.info_states(client.handler.records))
                    failures = [record for record in client.handler.records if record[0] >= logging.WARNING]
                    self.assertEqual(len(failures), 1)
                    self.assertIn(str(close_code), failures[0][3])
                    self.assert_safe(client.handler.records)

    async def test_unauthorized_intents_never_reach_ready(self):
        async with self.client(rejection=4014) as client:
            await asyncio.wait_for(client.scenario.identified.wait(), timeout=2)
            client.scenario.release.set()
            with self.assertRaises(GatewayError) as raised:
                await asyncio.wait_for(asyncio.wrap_future(client.start), timeout=2)
            self.assertEqual(raised.exception.close_code, 4014)
            self.assertFalse(raised.exception.recoverable)
            self.assertEqual(client.runtime.gateway.state, GatewayState.FAILED)
            self.assertFalse(client.runtime.gateway.is_ready())
            self.assertEqual(client.payloads, [])
            self.assertNotIn(GatewayState.READY, self.info_states(client.handler.records))
            self.assertEqual(sum(record[0] >= logging.WARNING for record in client.handler.records), 1)
            self.assert_safe(client.handler.records)

    async def test_token_cache_and_refresh_logs_follow_actual_credential_writes(self):
        async with self.client(start_gateway=False) as client:
            provider = client.runtime.api_client.token_provider
            first_token = self.tokens[-1]
            self.assertEqual(await self.call(client.runtime, provider.get_token()), first_token)
            self.assertEqual(self.token_requests, [{'appId': 'local-gateway-app', 'clientSecret': self.SECRET}])
            provider.invalidate(first_token)
            second_token = await self.call(client.runtime, provider.get_token())
            self.assertNotEqual(first_token, second_token)
            self.assertEqual(self.token_requests, [{'appId': 'local-gateway-app', 'clientSecret': self.SECRET}] * 2)
            self.assert_safe(client.handler.records)


if __name__ == '__main__':
    unittest.main()
