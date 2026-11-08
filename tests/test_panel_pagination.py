"""Exercise panel pagination through a real local HTTP transport."""
import unittest

from aiohttp import web

from botqraft.config import ConfigManager
from botqraft.network.api_client import ApiClient
from botqraft.network.exception import PlatformError
from botqraft.runtime import Runtime


class PanelPaginationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.responses = []
        self.queries = []
        app = web.Application()
        app.router.add_post('/app/getAppAccessToken', self.token)
        app.router.add_get('/v2/panels', self.panels)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        runtime = Runtime()
        runtime.config_manager = ConfigManager(runtime.logger, 'unused-test-config.yml')
        self.client = ApiClient(runtime)
        self.client._base_url = 'http://127.0.0.1:{}'.format(self.runner.addresses[0][1])
        await self.client.start()

    async def asyncTearDown(self):
        await self.client.close()
        await self.runner.cleanup()

    async def token(self, request):
        return web.json_response({'access_token': 'local-pagination-test-token', 'expires_in': 3600})

    async def panels(self, request):
        self.queries.append(dict(request.query))
        return web.json_response(self.responses.pop(0), headers={'X-Tps-trace-ID': 'pagination-test-trace'})

    async def test_final_page_may_omit_cursor(self):
        group_record = {'panel_id': 'group-panel', 'scope': 'group'}
        self.responses = [{'records': [group_record], 'is_end': True},
                          {'records': [], 'is_end': True}]
        self.assertEqual(await self.client.list_panels('group'), [group_record])
        self.assertEqual(await self.client.list_panels('c2c'), [])
        self.assertEqual([query['scope'] for query in self.queries], ['group', 'c2c'])

    async def test_collects_all_pages_when_final_cursor_is_omitted(self):
        first = {'panel_id': 'first-panel', 'scope': 'group'}
        last = {'panel_id': 'last-panel', 'scope': 'group'}
        self.responses = [{'records': [first], 'next_cursor': 'page-2', 'is_end': False},
                          {'records': [last], 'is_end': True}]
        self.assertEqual(await self.client.list_panels('group'), [first, last])
        self.assertEqual([query['cursor'] for query in self.queries], ['', 'page-2'])

    async def test_nonterminal_page_requires_cursor(self):
        self.responses = [{'records': [], 'is_end': False}]
        with self.assertRaises(PlatformError) as raised:
            await self.client.list_panels('group')
        self.assertEqual(raised.exception.http_code, 200)
        self.assertEqual(raised.exception.trace_id, 'pagination-test-trace')

    async def test_explicit_null_cursor_is_not_treated_as_omission(self):
        self.responses = [{'records': [], 'is_end': True, 'next_cursor': None}]
        with self.assertRaises(PlatformError) as raised:
            await self.client.list_panels('group')
        self.assertEqual(raised.exception.http_code, 200)
        self.assertEqual(raised.exception.trace_id, 'pagination-test-trace')

    async def test_repeated_cursor_stops_pagination(self):
        self.responses = [{'records': [], 'next_cursor': 'loop', 'is_end': False},
                          {'records': [], 'next_cursor': 'loop', 'is_end': False}]
        with self.assertRaises(PlatformError) as raised:
            await self.client.list_panels('group')
        self.assertEqual(raised.exception.http_code, 200)
        self.assertEqual(raised.exception.trace_id, 'pagination-test-trace')
        self.assertEqual([query['cursor'] for query in self.queries], ['', 'loop'])


if __name__ == '__main__':
    unittest.main()
