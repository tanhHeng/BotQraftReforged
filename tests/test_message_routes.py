"""Conversation routes: validated synchronously, URL-encoded and bound to their conversation."""
import asyncio

import pytest

from botqraft.api.types import C2C, Group

from harness.fake_platform import GROUP_OPENID


def send(bot, target, message):
    return asyncio.to_thread(bot.runtime.sender.send(target, message).result, 5)


async def test_targets_are_url_encoded_for_both_scenes(bot_factory, platform):
    bot = await bot_factory()
    # Unencoded, '#' would cut the path and '?' would start a query.
    for target, scene, conversation in ((Group('g#1?x'), 'group', 'g#1?x'), (C2C('u#2?y'), 'c2c', 'u#2?y')):
        receipt = await send(bot, target, 'hi')
        assert (receipt.scene, receipt.conversation) == (scene, conversation)
        assert (platform.sent[-1].scene, platform.sent[-1].conversation) == (scene, conversation)


@pytest.mark.parametrize('target', [Group(''), Group('  '), C2C(' \t'), C2C(None), 'group-route'])
async def test_invalid_targets_are_rejected_before_submission(bot_factory, platform, target):
    bot = await bot_factory()
    calls = len(platform.calls)
    with pytest.raises((ValueError, TypeError)):
        bot.runtime.sender.send(target, 'hi')
    assert len(platform.calls) == calls


async def test_receipt_from_another_conversation_cannot_be_referenced(bot_factory):
    bot = await bot_factory()
    receipt = await send(bot, Group(GROUP_OPENID), 'hi')
    with pytest.raises(ValueError, match='different conversation'):
        bot.runtime.sender.send(C2C(GROUP_OPENID), 'hi', refer_msg=receipt)
