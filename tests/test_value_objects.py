"""Message value objects, table-driven against the behavior docs/plugin-dev documents.

Expected payloads come from docs/plugin-dev/markdown.md, interactions.md and media.md, and from
the official text-chain and send-message schemas for tag and field shapes.
"""
import io

import pytest

from botqraft.api.qtext import (
    QFile, QImage, QKeyboardAction, QKeyboardActionCallback, QKeyboardActionCommand, QKeyboardActionJump,
    QKeyboardButton, QKeyboardCustom, QKeyboardModal, QKeyboardPermission, QKeyboardPermissionType,
    QKeyboardRenderData, QKeyboardTemplate, QMarkdown, QText, QTextAt, QTextInput, QVideo,
)
from botqraft.api.types import User

IMAGE_URL = 'https://example.com/a.png'


def doc_keyboard():
    # docs/plugin-dev/interactions.md, 添加自定义键盘
    return QKeyboardCustom([[QKeyboardButton(
        id='echo_button', render_data=QKeyboardRenderData(label='Echo', style=1),
        action=QKeyboardActionCommand(data='/echo Hello', permission=QKeyboardPermission(), enter=True, reply=True),
    )]])


def keyboard_of(*buttons):
    return QMarkdown('k').set_keyboard(QKeyboardCustom([list(buttons)])).to_payload()['keyboard']['content']['rows'][0]['buttons']


def markdown(content):
    return {'msg_type': 2, 'markdown': {'content': content}}


PAYLOADS = {
    'text is sent verbatim': (lambda: QText('<hello> *x*'), {'msg_type': 0, 'content': '<hello> *x*'}),
    'markdown append escapes QText HTML': (
        lambda: QMarkdown('**Echo**: ').append(QText('<hello>')), markdown('**Echo**: &lt;hello&gt;')),
    'markdown append keeps QMarkdown': (lambda: QMarkdown('a ').append(QMarkdown('**b**')), markdown('a **b**')),
    'QText + QMarkdown is escaped markdown': (lambda: QText('<t>') + QMarkdown('**m**'), markdown('&lt;t&gt;**m**')),
    'mention tag stays in markdown': (
        lambda: QMarkdown().append(QTextAt('member-1'), ' done'), markdown('<qqbot-at-user id="member-1" /> done')),
    'mention uses member_openid of a User': (
        lambda: QMarkdown().append(QTextAt(User(id='user-id', member_openid='member-2', user_openid='u'))),
        markdown('<qqbot-at-user id="member-2" />')),
    'mention sent alone is plain text': (
        lambda: QTextAt('member-1'), {'msg_type': 0, 'content': '<qqbot-at-user id="member-1" />'}),
    'input defaults: no show, reference false': (
        lambda: QTextInput('/echo hi'), markdown('<qqbot-cmd-input text="%2Fecho%20hi" reference="false" />')),
    'input encodes text and show once': (
        lambda: QTextInput('/echo hi', show='Edit me', reference=True),
        markdown('<qqbot-cmd-input text="%2Fecho%20hi" show="Edit%20me" reference="true" />')),
    'input limit is 100 characters before encoding': (
        lambda: QTextInput('\u4e2d' * 100, show='y' * 100),
        markdown('<qqbot-cmd-input text="{}" show="{}" reference="false" />'.format('%E4%B8%AD' * 100, 'y' * 100))),
    'URL image without a size': (lambda: QMarkdown('{}').format(QImage(IMAGE_URL)), markdown('![image]({})'.format(IMAGE_URL))),
    'URL image with a size field': (
        lambda: QMarkdown('{:208x320}').format(QImage(IMAGE_URL)), markdown('![image #208px #320px]({})'.format(IMAGE_URL))),
    'scalar fields use their format spec': (lambda: QMarkdown('{:03d} items').format(5), markdown('005 items')),
    'doubled braces are literal': (lambda: QMarkdown('{{x}} {}').format('y'), markdown('{x} y')),
    'custom keyboard from the docs': (
        lambda: QMarkdown('**Echo**: ').set_keyboard(doc_keyboard()),
        {**markdown('**Echo**: '), 'keyboard': {'content': {'rows': [{'buttons': [{
            'id': 'echo_button', 'render_data': {'label': 'Echo', 'style': 1},
            'action': {'type': 2, 'permission': {'type': 2}, 'data': '/echo Hello', 'enter': True, 'reply': True},
        }]}]}}}),
    'template keyboard is the short id form': (
        lambda: QMarkdown('t').set_keyboard(QKeyboardTemplate('template-1')), {**markdown('t'), 'keyboard': {'id': 'template-1'}}),
    'set_keyboard(None) removes the keyboard': (
        lambda: QMarkdown('t').set_keyboard(doc_keyboard()).set_keyboard(None), markdown('t')),
}


@pytest.mark.parametrize('build, expected', PAYLOADS.values(), ids=PAYLOADS.keys())
def test_payload(build, expected):
    assert build().to_payload() == expected


@pytest.mark.parametrize('operand', ['*x* & y', QText('*x* & y')], ids=['str', 'QText'])
def test_appended_plain_text_cannot_become_markup(operand):
    # markdown.md promises HTML and Markdown-special escaping; the exact escape form is not documented.
    content = QMarkdown('**a** ').append(operand).to_payload()['markdown']['content']
    assert content.startswith('**a** ')
    assert '&amp; y' in content
    assert '*x*' not in content


# interactions.md: an action without permission lets everyone click; QQ refuses clicks without one.
EVERYONE = {'type': 2}

BUTTONS = {
    'None is omitted, False and 0 are kept': (
        QKeyboardButton(render_data=QKeyboardRenderData(label='a', style=0),
                        action=QKeyboardActionCommand(data='/a', enter=False, anchor=0)),
        {'render_data': {'label': 'a', 'style': 0},
         'action': {'type': 2, 'data': '/a', 'permission': EVERYONE, 'enter': False, 'anchor': 0}}),
    **{'style {}'.format(style): (QKeyboardButton(render_data=QKeyboardRenderData(label='a', style=style)),
                                  {'render_data': {'label': 'a', 'style': style}}) for style in (3, 4)},
    'jump action type': (
        QKeyboardButton(action=QKeyboardActionJump(data=IMAGE_URL)), {'action': {'type': 0, 'data': IMAGE_URL, 'permission': EVERYONE}}),
    'callback action type': (
        QKeyboardButton(action=QKeyboardActionCallback(data='cb')), {'action': {'type': 1, 'data': 'cb', 'permission': EVERYONE}}),
    'integer action code': (
        QKeyboardButton(action=QKeyboardAction(2, data='/a')), {'action': {'type': 2, 'data': '/a', 'permission': EVERYONE}}),
    'specified users permission': (
        QKeyboardButton(action=QKeyboardActionCommand(data='/a', permission=QKeyboardPermission(
            QKeyboardPermissionType.SPECIFY, specify_user_ids=['u1']))),
        {'action': {'type': 2, 'data': '/a', 'permission': {'type': 0, 'specify_user_ids': ['u1']}}}),
    'admin permission': (
        QKeyboardButton(action=QKeyboardActionCommand(data='/a', permission=QKeyboardPermission(QKeyboardPermissionType.ADMIN))),
        {'action': {'type': 2, 'data': '/a', 'permission': {'type': 1}}}),
    'integer permission code': (
        QKeyboardButton(action=QKeyboardActionCommand(data='/a', permission=QKeyboardPermission(1))),
        {'action': {'type': 2, 'data': '/a', 'permission': {'type': 1}}}),
    'confirmation modal': (
        QKeyboardButton(action=QKeyboardActionCommand(data='/a', modal=QKeyboardModal(content='Sure?', confirm_text='Yes', cancel_text='No'))),
        {'action': {'type': 2, 'data': '/a', 'permission': EVERYONE,
                    'modal': {'content': 'Sure?', 'confirm_text': 'Yes', 'cancel_text': 'No'}}}),
    'set_permission(None) restores everyone': (
        QKeyboardButton(action=QKeyboardActionCommand(
            data='/a', permission=QKeyboardPermission(QKeyboardPermissionType.ADMIN)).set_permission(None)),
        {'action': {'type': 2, 'data': '/a', 'permission': EVERYONE}}),
}


@pytest.mark.parametrize('button, expected', BUTTONS.values(), ids=BUTTONS.keys())
def test_button_payload(button, expected):
    assert keyboard_of(button) == [expected]


class _UnseekableStream(io.RawIOBase):
    def readable(self):
        return True

    def seekable(self):
        return False


def _png() -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', (2, 2)).save(buffer, 'PNG')
    return buffer.getvalue()


ERRORS = {
    # markdown.md, 提及用户
    'mention of a User without member_openid': (lambda: QTextAt(User(id='u', user_openid='c2c')), TypeError),
    'mention of a non-string target': (lambda: QTextAt(123), TypeError),
    'empty mention id': (lambda: QTextAt(''), ValueError),
    **{'mention id containing {!r}'.format(char): ((lambda c=char: QTextAt('a' + c + 'b')), ValueError)
       for char in ('<', '>', '"', '&', '\n')},
    # markdown.md, 填入输入框
    'input text over 100 characters': (lambda: QTextInput('x' * 101), ValueError),
    'input show over 100 characters': (lambda: QTextInput('x', show='y' * 101), ValueError),
    'input reference not bool': (lambda: QTextInput('x', reference='yes'), TypeError),
    'input text not str': (lambda: QTextInput(1), TypeError),
    # markdown.md, 构造 Markdown 消息 / interactions.md
    'a second keyboard via +': (
        lambda: QMarkdown('a').set_keyboard(QKeyboardTemplate('t1')) + QMarkdown('b').set_keyboard(QKeyboardTemplate('t2')),
        ValueError),
    'empty template id': (lambda: QKeyboardTemplate(''), ValueError),
    'label over 10 characters': (lambda: QKeyboardRenderData(label='x' * 11), ValueError),
    'style outside 0, 1, 3, 4': (lambda: QKeyboardRenderData(style=2), ValueError),
    'modal content over 40 characters': (lambda: QKeyboardModal(content='x' * 41), ValueError),
    'modal content with a URL': (lambda: QKeyboardModal(content='see https://example.com'), ValueError),
    'modal content with www.': (lambda: QKeyboardModal(content='see www.example'), ValueError),
    'modal confirm over 4 characters': (lambda: QKeyboardModal(content='ok', confirm_text='12345'), ValueError),
    'modal cancel over 4 characters': (lambda: QKeyboardModal(content='ok', cancel_text='12345'), ValueError),
    'callback without data': (lambda: QKeyboardActionCallback(data=None), ValueError),
    'command without data': (lambda: QKeyboardActionCommand(data=None), ValueError),
    # interactions.md: wrong types raise TypeError, illegal values ValueError.
    'bool as permission type': (lambda: QKeyboardPermission(True), TypeError),
    'specify without a user list': (lambda: QKeyboardPermission(QKeyboardPermissionType.SPECIFY), TypeError),
    'specify with an empty user list': (
        lambda: QKeyboardPermission(QKeyboardPermissionType.SPECIFY, specify_user_ids=[]), ValueError),
    'admin with users': (lambda: QKeyboardPermission(QKeyboardPermissionType.ADMIN, specify_user_ids=['u']), ValueError),
    'switching permission type': (lambda: QKeyboardPermission().set_type(QKeyboardPermissionType.ADMIN), ValueError),
    'duplicate button ids across rows': (
        lambda: QKeyboardCustom([[QKeyboardButton(id='b')], [QKeyboardButton(id='b')]]), ValueError),
    'non-button in a row': (lambda: QKeyboardCustom([['b']]), TypeError),
    # media.md, 选择媒体来源 / 使用限制
    'plain string that is not a URL': (lambda: QImage('a.png'), ValueError),
    'empty bytes': (lambda: QImage(b'', name='a.png'), ValueError),
    'bytes without a name': (lambda: QImage(b'data'), ValueError),
    'binary stream without a name': (lambda: QFile(io.BytesIO(b'data')), ValueError),
    'stream that cannot seek': (lambda: QFile(_UnseekableStream(), name='a.bin'), ValueError),
    'text stream': (lambda: QFile(io.StringIO('text'), name='a.txt'), TypeError),
    'media combined with text': (lambda: QText('caption') + QImage(b'data', name='a.png'), TypeError),
    # markdown.md, 在 Markdown 里放图片
    'local markdown image cannot be a plain payload': (
        lambda: QMarkdown('{}').format(QImage(_png(), name='a.png')).to_payload(), ValueError),
    'video in markdown': (lambda: QMarkdown('{}').format(QVideo(b'data', name='a.mp4')), TypeError),
    'conversion on an image field': (lambda: QMarkdown('{!r}').format(QImage(_png(), name='a.png')), ValueError),
    'local markdown image that is not an image': (lambda: QMarkdown('{}').format(QImage(b'not an image', name='a.png')), ValueError),
}


@pytest.mark.parametrize('build, error', ERRORS.values(), ids=ERRORS.keys())
def test_rejected_construction(build, error):
    with pytest.raises(error):
        build()


@pytest.mark.parametrize('content', [None, b''], ids=['missing', 'empty'])
def test_local_files_must_exist_and_not_be_empty(tmp_path, content):
    path = tmp_path / 'a.png'
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(ValueError):
        QImage(path)


def test_plain_text_plus_input_becomes_markdown_with_a_warning():
    with pytest.warns(UserWarning):
        combined = QText('<a> ') + QTextInput('/echo hi')
    assert combined.to_payload() == markdown('&lt;a&gt; <qqbot-cmd-input text="%2Fecho%20hi" reference="false" />')


def test_plus_leaves_both_operands_unchanged():
    left, right = QMarkdown('**a**'), QText('<b>')
    assert (left + right).to_payload() == markdown('**a**&lt;b&gt;')
    assert left.to_payload() == markdown('**a**')
    assert right.to_payload() == {'msg_type': 0, 'content': '<b>'}


def test_markdown_append_preserves_local_image_references() -> None:
    first = QImage(_png(), name='first.png')
    second = QImage(_png(), name='second.png')
    left = QMarkdown('{}').format(first)
    right = QMarkdown('{}').format(second)
    first_url, = left._images
    second_url, = right._images

    left.append(' & ', right)

    assert left.text == f'![image #2px #2px]({first_url}) &amp; ![image #2px #2px]({second_url})'
    assert left._images == {first_url: first, second_url: second}
    assert right._images == {second_url: second}


def test_failed_append_leaves_the_message_unchanged():
    text = QText('a')
    with pytest.raises(TypeError):
        text.append('prefix', QTextInput('x'))
    assert text.to_payload() == {'msg_type': 0, 'content': 'a'}
    first = QMarkdown('a').set_keyboard(QKeyboardTemplate('t1'))
    second = QMarkdown('b').set_keyboard(QKeyboardTemplate('t2'))
    with pytest.raises(ValueError):
        first.append('prefix', second)
    assert first.to_payload() == {**markdown('a'), 'keyboard': {'id': 't1'}}
    assert second.to_payload() == {**markdown('b'), 'keyboard': {'id': 't2'}}


def test_copy_owns_its_keyboard():
    original = QMarkdown('a').set_keyboard(QKeyboardTemplate('t1'))
    copy = original.copy()
    assert copy.to_payload() == original.to_payload()
    copy.get_keyboard().set_id('t2')
    assert original.to_payload()['keyboard'] == {'id': 't1'}
    assert copy.to_payload()['keyboard'] == {'id': 't2'}


def test_failed_setter_keeps_the_previous_value():
    render = QKeyboardRenderData(label='ok')
    with pytest.raises(ValueError):
        render.set_label('x' * 11)
    assert keyboard_of(QKeyboardButton(render_data=render)) == [{'render_data': {'label': 'ok'}}]
