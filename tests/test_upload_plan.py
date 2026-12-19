"""Chunked upload plans: parts are uploaded in index order and malformed plans are rejected."""
import asyncio
import hashlib

import pytest

from botqraft.api.exception import NetworkError
from botqraft.api.qtext import QImage
from botqraft.api.types import Group

from harness.fake_platform import GROUP_OPENID

PREPARE = r'/v2/(groups|users)/[^/]+/upload_prepare'
PART_PUT = r'/upload/[^/]+/\d+'
PART_FINISH = r'/v2/(groups|users)/[^/]+/upload_part_finish'
MERGE = r'/v2/(groups|users)/[^/]+/files'
DATA = b'0123456789'  # 10 bytes in blocks of 4: two full chunks and a final 2-byte chunk


def send(bot, target, message):
    return asyncio.to_thread(bot.runtime.sender.send(target, message).result, 5)


def plan_with(platform, indices, block_size=4):
    @platform.route('POST', PREPARE)
    async def prepare(call):
        parts = [{'index': index, 'presigned_url': f'{platform.base_url}/upload/plan/{index}'} for index in indices]
        return {'upload_id': 'plan', 'block_size': block_size, 'parts': parts}


@pytest.mark.parametrize('indices', [[3, 1, 2], [2, 0, 1]], ids=['one-based', 'zero-based'])
async def test_shuffled_parts_upload_in_index_order(bot_factory, platform, indices):
    bot = await bot_factory()
    plan_with(platform, indices)
    await send(bot, Group(GROUP_OPENID), QImage(DATA, name='plan.png'))
    first = min(indices)
    chunks = [DATA[0:4], DATA[4:8], DATA[8:10]]
    assert [(call.path, call.body) for call in platform.calls_to('PUT', PART_PUT)] == [
        (f'/upload/plan/{first + position}', chunk) for position, chunk in enumerate(chunks)]
    assert [{key: call.json[key] for key in ('part_index', 'block_size', 'md5')}
            for call in platform.calls_to('POST', PART_FINISH)] == [
        {'part_index': first + position, 'block_size': str(len(chunk)), 'md5': hashlib.md5(chunk).hexdigest()}
        for position, chunk in enumerate(chunks)]


@pytest.mark.parametrize('indices', [[1, 2, 4], [0, 2, 3]], ids=['one-based', 'zero-based'])
async def test_parts_with_a_gap_are_rejected(bot_factory, platform, indices):
    bot = await bot_factory()
    plan_with(platform, indices)
    with pytest.raises(NetworkError, match='not indexed contiguously'):
        await send(bot, Group(GROUP_OPENID), QImage(DATA, name='plan.png'))
    assert not platform.calls_to('PUT', PART_PUT)
    assert not platform.calls_to('POST', MERGE)


async def test_plan_without_parts_merges_directly(bot_factory, platform):
    bot = await bot_factory()
    plan_with(platform, [])
    await send(bot, Group(GROUP_OPENID), QImage(DATA, name='plan.png'))
    assert not platform.calls_to('PUT', PART_PUT)
    assert not platform.calls_to('POST', PART_FINISH)
    assert platform.calls_to('POST', MERGE)[0].json['upload_id'] == 'plan'
