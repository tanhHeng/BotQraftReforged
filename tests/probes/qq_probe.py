"""Real-platform probe: behavior only a live QQ client can confirm.

Install by copying this file into the plugins directory of a real deployment (for example
``test/plugins/``), then send ``/probe`` in a group (@ the bot) or a C2C chat. ``/probe`` lists the
cases and what you should see; ``/probe <case>`` runs one. Every send's outcome is written to the
bot log as ``qq_probe <case> #<n>: ok ...`` or ``failed <category> <codes>``, so platform rejections
are visible without spending more passive replies.

The fake platform in tests/harness encodes official rules (passive reply counts, media store);
``reply-limit`` and the media cases check those assumptions against the real platform.
"""
import io
import struct
import threading
import zlib
from concurrent.futures import Future
from types import ModuleType
from typing import Callable

from botqraft.api.command import QQCommandSource, SimpleCommandBuilder, Text
from botqraft.api.event import QQInteraction
from botqraft.api.qtext import (
    QFile, QImage, QKeyboardActionCallback, QKeyboardActionCommand, QKeyboardButton, QKeyboardCustom,
    QKeyboardRenderData, QMarkdown, QText, QTextAt, QTextInput,
)
from botqraft.api.types import QQPluginServerInterface

PLUGIN_METADATA = {
    'id': 'qq_probe',
    'version': '1.0.0',
    'name': 'QQ Probe',
    'description': 'Manual real-platform checks for BotQraft developers',
    'dependencies': {'botqraft': '>=0.1.0'},
}

CALLBACK_BUTTON = 'qq_probe_callback'


def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A solid-color PNG built with the standard library, so the probe needs no Pillow."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
    rows = b''.join(b'\x00' + bytes(rgb) * width for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def _pillow_images() -> dict[str, bytes]:
    try:
        from PIL import Image
    except ImportError:
        return {}
    images = {}
    for name, save_format in (('jpeg', 'JPEG'), ('gif', 'GIF'), ('webp', 'WEBP')):
        buffer = io.BytesIO()
        Image.new('RGB', (120, 60), (40, 120, 200)).save(buffer, save_format)
        images[name] = buffer.getvalue()
    return images


class Probe:
    def __init__(self, server: QQPluginServerInterface) -> None:
        self.server = server
        self.cases = {
            'mention': ('Group only. First line shows a real @you; second line shows the raw <qqbot-at-user> tag text.',
                        self.mention),
            'input': ('Tapping "fill /probe list" fills /probe list into your input box.', self.input),
            'keyboard': ('Two buttons. "list" inserts @bot /probe list; "callback" stops its spinner and the log shows '
                         '"qq_probe callback answered".', self.keyboard),
            'image': ('A 240x120 red image message.', self.image),
            'markdown-image': ('Markdown with a green 240x120 image, then the same image forced to 120x60.', self.markdown_image),
            'formats': ('One Markdown image per format: PNG always, JPEG/GIF/WebP when Pillow is installed.', self.formats),
            'file': ('A downloadable file card named probe.txt.', self.file),
            'quote': ('A reply that quotes your /probe message.', self.quote),
            'recall': ('A message that disappears about 3 seconds later; the log shows the delete result.', self.recall),
            'reply-limit': ('Sends one reply more than the platform allows (group 5, C2C 4). The log shows the last '
                            'one rejected; anything else means tests/harness/platform_rules.py is out of date.',
                            self.reply_limit),
        }

    # Reporting

    def watch(self, case: str, index: int, future: Future) -> Future:
        def report(done: Future) -> None:
            error = done.exception()
            if error is None:
                result = done.result()
                identity = getattr(getattr(result, 'receipt_data', None), 'id', None)
                self.server.logger.info('qq_probe %s #%d: ok %s', case, index, identity or '')
            else:
                codes = ' '.join('{}={}'.format(name, getattr(error, name)) for name in ('http_code', 'err_code', 'code')
                                 if getattr(error, name, None) is not None)
                category = getattr(getattr(error, 'category', None), 'value', None)
                # Errors without a category were raised locally, before anything reached QQ.
                detail = '{} {}'.format(category, codes) if category else 'locally {}: {}'.format(type(error).__name__, error)
                self.server.logger.warning('qq_probe %s #%d: failed %s', case, index, detail)
        future.add_done_callback(report)
        return future

    def submit(self, case: str, index: int, call: Callable[[], Future]) -> Future:
        """Run a submission; a synchronous rejection becomes a failed Future so it is logged like the rest."""
        try:
            future = call()
        except Exception as error:
            future = Future()
            future.set_exception(error)
        return self.watch(case, index, future)

    def reply(self, case: str, source: QQCommandSource, message, index: int = 1, **kwargs) -> Future:
        return self.submit(case, index, lambda: source.reply(message, return_future=True, **kwargs))

    # Commands

    def list(self, source: QQCommandSource) -> None:
        lines = ['/probe <case>, then check:'] + ['{}: {}'.format(name, expected) for name, (expected, _) in self.cases.items()]
        source.reply(QText('\n'.join(lines)))

    def run(self, source: QQCommandSource, case: str) -> None:
        if case == 'list':
            self.list(source)
            return
        entry = self.cases.get(case)
        if entry is None:
            source.reply(QText('Unknown case {}. Send /probe for the list.'.format(case)))
            return
        self.server.logger.info('qq_probe %s: expect: %s', case, entry[0])
        entry[1](source)

    # Cases

    def mention(self, source: QQCommandSource) -> None:
        if source.scene != 'group':
            source.reply(QText('mention needs a group chat.'))
            return
        self.reply('mention', source, QMarkdown().append(QTextAt(source.user), ' markdown mention'), 1)
        self.reply('mention', source, QTextAt(source.user) + ' plain-text mention', 2)

    def input(self, source: QQCommandSource) -> None:
        self.reply('input', source, QMarkdown('Tap: ').append(QTextInput('/probe list', show='fill /probe list')))

    def keyboard(self, source: QQCommandSource) -> None:
        keyboard = QKeyboardCustom([[
            QKeyboardButton(id='qq_probe_list', render_data=QKeyboardRenderData(label='list', style=1),
                            action=QKeyboardActionCommand(data='/probe list')),
            QKeyboardButton(id=CALLBACK_BUTTON, render_data=QKeyboardRenderData(label='callback', style=4),
                            action=QKeyboardActionCallback(data='qq_probe')),
        ]])
        self.reply('keyboard', source, QMarkdown('**Probe buttons**').set_keyboard(keyboard))

    def on_interaction(self, event: QQInteraction) -> None:
        data = event.interaction_data.data
        resolved = data.resolved if data is not None else None
        if resolved is not None and resolved.button_id == CALLBACK_BUTTON:
            future = self.server.respond_interaction(event, 0)
            future.add_done_callback(lambda done: self.server.logger.info(
                'qq_probe callback answered: %s', done.exception() or 'ok'))

    def image(self, source: QQCommandSource) -> None:
        self.reply('image', source, QImage(_png(240, 120, (220, 40, 40)), name='probe.png'))

    def markdown_image(self, source: QQCommandSource) -> None:
        image = QImage(_png(240, 120, (40, 180, 80)), name='probe.png')
        self.reply('markdown-image', source, QMarkdown('Natural size:\n\n{}\n\nForced 120x60:\n\n{:120x60}').format(image, image))

    def formats(self, source: QQCommandSource) -> None:
        images = {'png': _png(120, 60, (40, 120, 200)), **_pillow_images()}
        for index, (name, data) in enumerate(images.items(), 1):
            self.reply('formats', source, QMarkdown('**{}**\n\n{}').format(name, QImage(data, name='probe.' + name)), index)

    def file(self, source: QQCommandSource) -> None:
        self.reply('file', source, QFile(b'BotQraft probe file\n', name='probe.txt'))

    def quote(self, source: QQCommandSource) -> None:
        self.reply('quote', source, QText('quoted reply'), refer_msg=True)

    def recall(self, source: QQCommandSource) -> None:
        sent = self.reply('recall', source, QText('this message will be recalled'))

        def delete(done: Future) -> None:
            # Done callbacks run on the network loop's thread; never block it.
            if done.exception() is None:
                timer = threading.Timer(3, lambda: self.submit(
                    'recall', 2, lambda: self.server.delete_message(done.result(), return_future=True)))
                timer.daemon = True
                timer.start()
        sent.add_done_callback(delete)

    def reply_limit(self, source: QQCommandSource) -> None:
        allowed = 5 if source.scene == 'group' else 4
        for index in range(1, allowed + 2):
            # Sequential, so the platform sees the replies in order.
            try:
                self.reply('reply-limit', source, QText('reply {}/{}'.format(index, allowed)), index).result(timeout=30)
            except Exception:
                pass


_probe: Probe | None = None


def on_load(server: QQPluginServerInterface, prev_module: ModuleType | None) -> None:
    global _probe
    _probe = Probe(server)
    builder = SimpleCommandBuilder()
    builder.command('/probe', _probe.list)
    builder.command('/probe <case>', lambda source, context: _probe.run(source, context['case']))
    builder.arg('case', Text)
    builder.register(server)
    server.register_help_message('/probe', 'Run a real-platform probe case')


def on_interaction(server: QQPluginServerInterface, event: QQInteraction) -> None:
    if _probe is not None:
        _probe.on_interaction(event)
