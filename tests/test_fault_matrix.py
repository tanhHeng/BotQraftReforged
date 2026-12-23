"""Every public send path against every kind of platform failure.

Expected outcomes follow docs/api-reference/exception.md: a definite rejection is a PlatformError; when the
platform may already have applied the send, the Future fails with ResultUnknownError. Harness
teardown adds the rest: no media-store residue (docs/plugin-dev/markdown.md), no credential in any
log call, and no request that breaks the official rules.
"""
import asyncio
import queue
from types import SimpleNamespace

import pytest

from botqraft.api.exception import NetworkError, PlatformError, ResultUnknownError
from botqraft.message import message_sender

from harness import faults

HTTP_TIMEOUT = 1

PROBE = '''
import io
import queue
from PIL import Image
from botqraft.api.command import SimpleCommandBuilder
from botqraft.api.qtext import QImage, QKeyboardActionCallback, QKeyboardButton, QKeyboardCustom, QKeyboardRenderData, QMarkdown
PLUGIN_METADATA = {'id': 'send_probe', 'version': '1.0.0'}
futures = queue.Queue()
def png():
    buffer = io.BytesIO()
    Image.new('RGB', (8, 4), 'red').save(buffer, 'PNG')
    return QImage(buffer.getvalue(), name='probe.png')
MESSAGES = {
    'text': lambda: 'hello',
    'markdown': lambda: QMarkdown('**hello**'),
    # No permission on purpose: the platform rules reject buttons without one.
    'keyboard': lambda: QMarkdown('**pick**').set_keyboard(QKeyboardCustom([[QKeyboardButton(
        render_data=QKeyboardRenderData(label='go'), action=QKeyboardActionCallback(data='go'))]])),
    'image': png,
    'markdown-image': lambda: QMarkdown('{}').format(png()),
}
def handler(mode, kind):
    def run(source):
        message = MESSAGES[kind]()
        if mode == 'reply':
            futures.put(source.reply(message, return_future=True))
        else:
            futures.put(source.get_server().send(source.target, message, return_future=True))
    return run
def on_load(server, prev_module):
    builder = SimpleCommandBuilder()
    for mode in ('reply', 'send'):
        for kind in MESSAGES:
            builder.command('/{}-{}'.format(mode, kind), handler(mode, kind))
    builder.register(server)
'''

SENDS = [(mode, kind) for mode in ('reply', 'send') for kind in ('text', 'markdown', 'keyboard', 'image', 'markdown-image')]
MESSAGE_ROUTE = r'/v2/(groups|users)/[^/]+/messages'

# Fault on the final message POST -> the documented outcome class.
SUBMISSION_FAULTS = {
    'business-rejection': (lambda: faults.reject(40054002), PlatformError),
    'server-error': (lambda: faults.server_error(503), PlatformError),
    'audit-pending': (faults.audit_pending, ResultUnknownError),
    'malformed-success': (faults.malformed_success, ResultUnknownError),
    'connection-dropped': (faults.drop_connection, ResultUnknownError),
    'timeout': (lambda: faults.stall(HTTP_TIMEOUT * 5), ResultUnknownError),
}

# Upload steps each media kind passes through before its message POST.
UPLOAD_ROUTES = {
    'image': [('POST', r'/v2/(groups|users)/[^/]+/upload_prepare'), ('PUT', r'/upload/[^/]+/\d+'),
              ('POST', r'/v2/(groups|users)/[^/]+/upload_part_finish'), ('POST', r'/v2/(groups|users)/[^/]+/files')],
    'markdown-image': [('POST', '/v2/media-images/prepare'), ('PUT', r'/upload-image/[^/]+'),
                       ('POST', '/v2/media-images/complete')],
}
UPLOAD_FAULTS = {'business-rejection': lambda: faults.reject(40034004), 'server-error': lambda: faults.server_error(503),
                 'connection-dropped': faults.drop_connection}
# Per-chunk steps the platform's upload_config retry policy covers (rich-media docs).
CHUNK_ROUTES = UPLOAD_ROUTES['image'][1:3]


class Prober:
    def __init__(self, bot, platform, scene):
        self.platform = platform
        self.scene = scene
        self.futures = bot.runtime.plugin_manager.get_plugin_from_id('send_probe').entry_module_instance.futures
        self._ids = iter(range(1, 10_000))

    async def run(self, mode, kind):
        """Trigger one send and return its settled Future."""
        msg_id = '{}-{}-{}-{}'.format(self.scene, mode, kind, next(self._ids))
        push = self.platform.push_group_at if self.scene == 'group' else self.platform.push_c2c
        await push('/{}-{}'.format(mode, kind), msg_id=msg_id)
        future = await asyncio.to_thread(self.futures.get, timeout=5)
        await asyncio.wait_for(asyncio.wrap_future(future), timeout=HTTP_TIMEOUT * 10)
        return future


@pytest.fixture(params=['group', 'c2c'])
async def prober(request, bot_factory, platform):
    bot = await bot_factory(plugins={'send_probe': PROBE}, config={'http.timeout': HTTP_TIMEOUT})
    return Prober(bot, platform, request.param)


async def settle(prober, mode, kind):
    try:
        return await prober.run(mode, kind)
    except NetworkError as error:
        return error


async def test_every_send_path_succeeds_without_faults(prober, platform, subtests):
    for mode, kind in SENDS:
        with subtests.test(send=mode, kind=kind):
            sent_before = len(platform.sent)
            result = await settle(prober, mode, kind)
            assert not isinstance(result, NetworkError), result
            assert len(platform.sent) == sent_before + 1


async def test_submission_faults_report_the_documented_outcome(prober, platform, subtests):
    for (mode, kind), fault_name in [(send, name) for send in SENDS for name in SUBMISSION_FAULTS]:
        make_fault, expected = SUBMISSION_FAULTS[fault_name]
        with subtests.test(send=mode, kind=kind, fault=fault_name):
            platform.fail('POST', MESSAGE_ROUTE, make_fault())
            result = await settle(prober, mode, kind)
            platform.clear_faults()
            assert isinstance(result, expected), result
            if expected is PlatformError:
                assert not isinstance(result, ResultUnknownError)
    # The bot still sends normally after every failure above.
    assert not isinstance(await settle(prober, 'reply', 'text'), NetworkError)


async def test_persistent_upload_faults_fail_the_send_and_post_no_message(prober, platform, subtests):
    for kind, routes in UPLOAD_ROUTES.items():
        for method, route in routes:
            for fault_name, make_fault in UPLOAD_FAULTS.items():
                with subtests.test(kind=kind, route=route, fault=fault_name):
                    sent_before = len(platform.sent)
                    # Outlasts upload_config.retry_timeout, so retried chunk steps fail too.
                    platform.fail(method, route, make_fault(), times=1000)
                    result = await settle(prober, 'reply', kind)
                    platform.clear_faults()
                    assert isinstance(result, NetworkError), result
                    assert len(platform.sent) == sent_before


async def test_one_transient_chunk_fault_is_retried_within_upload_config(prober, platform, subtests):
    for method, route in CHUNK_ROUTES:
        for fault_name in ('server-error', 'connection-dropped'):
            with subtests.test(route=route, fault=fault_name):
                sent_before = len(platform.sent)
                platform.fail(method, route, UPLOAD_FAULTS[fault_name]())
                result = await settle(prober, 'reply', 'image')
                platform.clear_faults()
                assert not isinstance(result, NetworkError), result
                assert len(platform.sent) == sent_before + 1


async def test_chunk_retries_back_off_except_when_upload_config_paces_them(prober, platform, monkeypatch, subtests):
    platform.UPLOAD_RETRY_TIMEOUT = 300
    delays = []

    async def pause(seconds):
        delays.append(seconds)

    monkeypatch.setattr(message_sender, 'asyncio', SimpleNamespace(**(vars(asyncio) | {'sleep': pause})))
    monkeypatch.setattr(message_sender, 'random', SimpleNamespace(uniform=lambda low, high: (low + high) / 2))
    for method, route in CHUNK_ROUTES:
        with subtests.test(route=route, fault='server-error'):
            delays.clear()
            platform.fail(method, route, faults.reject(50000001, status=503), times=1000)
            assert isinstance(await settle(prober, 'reply', 'image'), PlatformError)
            platform.clear_faults()
            assert delays == [1.5, 2.5, 4.5, 8.5, 16.5]
    with subtests.test(fault='platform-paced'):
        delays.clear()
        platform.fail(*CHUNK_ROUTES[1], faults.reject(40093001), times=8)
        result = await settle(prober, 'reply', 'image')
        assert not isinstance(result, NetworkError), result
        assert delays == [1] * 8
