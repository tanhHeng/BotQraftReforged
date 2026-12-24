"""Panel pagination through the real HTTP transport."""
import pytest
from aiohttp import web

from botqraft.network.exception import PlatformError

TRACE_ID = 'pagination-test-trace'


@pytest.fixture
async def panel_pages(platform):
    """Responses served in order to GET /v2/panels."""
    pages = []

    @platform.route('GET', '/v2/panels')
    async def serve(call):
        return web.json_response(pages.pop(0), headers={'X-Tps-trace-ID': TRACE_ID})

    return pages


def panel_queries(platform):
    return [call.query for call in platform.calls_to('GET', '/v2/panels')]


async def test_final_page_may_omit_cursor(network_factory, platform, panel_pages):
    stack = await network_factory()
    group_record = {'panel_id': 'group-panel', 'scope': 'group'}
    panel_pages[:] = [{'records': [group_record], 'is_end': True}, {'records': [], 'is_end': True}]
    assert await stack.call(stack.runtime.api_client.list_panels('group')) == [group_record]
    assert await stack.call(stack.runtime.api_client.list_panels('c2c')) == []
    assert [query['scope'] for query in panel_queries(platform)] == ['group', 'c2c']


async def test_scope_without_panels_may_omit_records(network_factory, platform, panel_pages):
    stack = await network_factory()
    panel_pages[:] = [{'is_end': True}]
    assert await stack.call(stack.runtime.api_client.list_panels('group')) == []
    assert len(panel_queries(platform)) == 1


async def test_collects_all_pages_when_final_cursor_is_omitted(network_factory, platform, panel_pages):
    stack = await network_factory()
    first = {'panel_id': 'first-panel', 'scope': 'group'}
    last = {'panel_id': 'last-panel', 'scope': 'group'}
    panel_pages[:] = [{'records': [first], 'next_cursor': 'page-2', 'is_end': False}, {'records': [last], 'is_end': True}]
    assert await stack.call(stack.runtime.api_client.list_panels('group')) == [first, last]
    assert [query['cursor'] for query in panel_queries(platform)] == ['', 'page-2']


async def test_empty_cursor_ends_pagination(network_factory, platform, panel_pages):
    stack = await network_factory()
    record = {'panel_id': 'only-panel', 'scope': 'group'}
    panel_pages[:] = [{'records': [record], 'next_cursor': '', 'is_end': False}]
    assert await stack.call(stack.runtime.api_client.list_panels('group')) == [record]
    assert len(panel_queries(platform)) == 1


@pytest.mark.parametrize('pages', [
    pytest.param([{'records': [], 'is_end': False}], id='nonterminal-page-without-cursor'),
    pytest.param([{'next_cursor': 'page-2', 'is_end': False}], id='nonterminal-page-without-records'),
    pytest.param([{'records': [], 'is_end': True, 'next_cursor': None}], id='explicit-null-cursor'),
    pytest.param([{'records': [], 'next_cursor': 'loop', 'is_end': False}] * 2, id='repeated-cursor'),
])
async def test_invalid_pagination_is_a_platform_error_with_trace(network_factory, panel_pages, pages):
    stack = await network_factory()
    panel_pages[:] = pages
    with pytest.raises(PlatformError) as raised:
        await stack.call(stack.runtime.api_client.list_panels('group'))
    assert (raised.value.http_code, raised.value.trace_id) == (200, TRACE_ID)
    assert not panel_pages, 'pagination stopped before consuming every scripted page'
