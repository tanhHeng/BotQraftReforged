"""Media message content. Construction validates and snapshots sources; MessageSender uploads them."""
from __future__ import annotations

import hashlib
import io
import os
import struct
from pathlib import Path
from threading import Lock
from typing import IO, ClassVar
from typing_extensions import Self

MAX_MEDIA_SIZE = 200 * 1024 * 1024
_MD5_10M_SIZE = 10002432
_DIGEST_BLOCK = 1024 * 1024

MediaSource = str | os.PathLike | bytes | bytearray | memoryview | IO[bytes]


class QMediaBase:
    """One QQ media message: image, video, voice or file. Not combinable with text or keyboards."""
    file_type: ClassVar[int]

    def __init__(self: Self, source: MediaSource, *, name: str | None = None) -> None:
        """Validate a media source and take the snapshot required for a later upload.

        :param source: An http(s) URL string, a local path, bytes-like data, or a readable seekable binary stream.
            Local files must be passed as os.PathLike; other strings are rejected. Streams are read from their
            current position and must stay open and unmodified until the send Future completes.
        :param name: File name sent to QQ. Required for bytes and streams; defaults to the path name for files.
        :raises TypeError: The class is abstract or the source type is unsupported.
        :raises ValueError: The URL, path, stream, name or size is invalid.
        """
        if type(self) is QMediaBase:
            raise TypeError('QMediaBase is abstract; use QImage, QVideo, QVoice or QFile')
        if name is not None:
            _check_name(name)
        self._url: str | None = None
        self._path: Path | None = None
        self._data: bytes | None = None
        self._stream: IO[bytes] | None = None
        self._start = 0
        if isinstance(source, str):
            if not source.startswith(('http://', 'https://')):
                raise ValueError('str media sources must be http(s) URLs; use pathlib.Path for local files')
            self._url = source
        elif isinstance(source, os.PathLike):
            path = Path(source)
            if not path.is_file():
                raise ValueError('media path is not an existing regular file')
            if not os.access(path, os.R_OK):
                raise ValueError('media path is not readable')
            _check_size(path.stat().st_size)
            self._path = path
            name = path.name if name is None else name
        elif isinstance(source, (bytes, bytearray, memoryview)):
            self._data = bytes(source)
            _check_size(len(self._data))
        elif isinstance(source, io.TextIOBase):
            raise TypeError('media streams must be binary')
        elif all(callable(getattr(source, method, None)) for method in ('read', 'seek', 'tell', 'seekable', 'readable')):
            if not source.readable() or not source.seekable():
                raise ValueError('media streams must be readable and seekable')
            self._start = source.tell()
            end = source.seek(0, io.SEEK_END)
            source.seek(self._start)
            _check_size(end - self._start)
            self._stream = source
        else:
            raise TypeError('media source must be an http(s) URL, os.PathLike, bytes-like data or a binary stream')
        if name is None and self._url is None:
            raise ValueError('name is required for bytes and stream media sources')
        self.name = name

    @property
    def url(self: Self) -> str | None:
        """The http(s) URL source, or None for local and in-memory sources."""
        return self._url

    def _open(self: Self) -> _MediaReader:
        """Open a reader over the uploaded byte range; call close when the upload ends."""
        if self._path is not None:
            return _MediaReader(open(self._path, 'rb'), 0, owned=True)
        if self._data is not None:
            return _MediaReader(io.BytesIO(self._data), 0, owned=True)
        if self._stream is not None:
            return _MediaReader(self._stream, self._start, owned=False)
        raise ValueError('URL media sources are uploaded by URL')

    def __deepcopy__(self: Self, memo: dict) -> Self:
        # Sources are validated snapshots and streams cannot be copied, so copies of messages share the media.
        return self

    def __repr__(self: Self) -> str:
        source = self._url if self._url is not None else self._path if self._path is not None else 'bytes' if self._data is not None else 'stream'
        return f'{type(self).__name__}({source!r}, name={self.name!r})'


class QImage(QMediaBase):
    """Image media (file_type=1); supported formats and size downgrades are decided by QQ."""
    file_type = 1

    def _markdown_header(self: Self) -> tuple[str, int, int]:
        """Validate a local source for Markdown embedding and read its content type and pixel size.

        :raises ValueError: The source is a URL, not a PNG/JPEG/GIF/WebP image, or larger than 10 MiB.
        """
        reader = self._open()
        try:
            header = _read_image_header(reader)
            if reader.read(MAX_MARKDOWN_IMAGE_SIZE, 1):
                raise ValueError('Markdown images must not exceed 10 MiB')
            return header
        finally:
            reader.close()

    def _markdown_upload(self: Self) -> tuple[str, str, bytes, str, str]:
        """Re-validate and read the source for the QQ media store; call off the network loop.

        :return: File name with the extension QQ requires for the content type, content type, bytes, MD5 and SHA-1.
        :raises ValueError: The source is no longer a valid Markdown image.
        """
        reader = self._open()
        try:
            content_type = _read_image_header(reader)[0]
            data = reader.read(0, MAX_MARKDOWN_IMAGE_SIZE + 1)
        finally:
            reader.close()
        if len(data) > MAX_MARKDOWN_IMAGE_SIZE:
            raise ValueError('Markdown images must not exceed 10 MiB')
        # QQ rejects names whose extension differs from the declared content type.
        name = Path(self.name).stem + _IMAGE_EXTENSIONS[content_type]
        return name, content_type, data, hashlib.md5(data).hexdigest(), hashlib.sha1(data).hexdigest()


class QVideo(QMediaBase):
    """Video media (file_type=2)."""
    file_type = 2


class QVoice(QMediaBase):
    """Voice media (file_type=3); QQ expects silk audio and BotQraft does not transcode."""
    file_type = 3


class QFile(QMediaBase):
    """File media (file_type=4), shown as a downloadable file card."""
    file_type = 4


class _MediaReader:
    """Thread-safe positional reads; close waits for an in-flight read."""

    def __init__(self: Self, file: IO[bytes], start: int, *, owned: bool) -> None:
        self._file = file
        self._start = start
        self._owned = owned
        self._lock = Lock()
        self._closed = False

    def read(self: Self, offset: int, length: int) -> bytes:
        """Read up to length bytes at offset, looping over short reads; fewer bytes only at end of data."""
        chunks = []
        with self._lock:
            if self._closed:
                raise ValueError('media reader is closed')
            self._file.seek(self._start + offset)
            while length > 0:
                data = self._file.read(length)
                if not isinstance(data, bytes):
                    raise TypeError('media stream must return bytes')
                if not data:
                    break
                chunks.append(data)
                length -= len(data)
        return b''.join(chunks)

    def read_part(self: Self, offset: int, length: int) -> tuple[bytes, str]:
        """Read exactly one planned chunk and its MD5, off the network loop."""
        data = self.read(offset, length)
        if len(data) != length:
            raise ValueError('media source changed during upload')
        return data, hashlib.md5(data).hexdigest()

    def digest(self: Self) -> dict[str, str | int]:
        """Read the whole range once and return size, md5, sha1 and md5_10m."""
        md5, sha1, md5_10m = hashlib.md5(), hashlib.sha1(), hashlib.md5()
        size = 0
        while True:
            block = self.read(size, _DIGEST_BLOCK)
            if not block:
                break
            md5.update(block)
            sha1.update(block)
            if size < _MD5_10M_SIZE:
                md5_10m.update(block[:_MD5_10M_SIZE - size])
            size += len(block)
            if size > MAX_MEDIA_SIZE:
                break
        _check_size(size)
        return {'size': size, 'md5': md5.hexdigest(), 'sha1': sha1.hexdigest(), 'md5_10m': md5_10m.hexdigest()}

    def close(self: Self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                if self._owned:
                    self._file.close()


def _check_size(size: int) -> None:
    if size <= 0:
        raise ValueError('media must not be empty')
    if size > MAX_MEDIA_SIZE:
        raise ValueError('media exceeds the 200 MiB QQ upload limit')


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not name.strip():
        raise ValueError('media name must be a non-empty string')
    if any(char in name for char in '/\\') or any(ord(char) < 32 for char in name):
        raise ValueError('media name must not contain path separators or control characters')


# Formats and size accepted by the QQ media store for Markdown images.
MAX_MARKDOWN_IMAGE_SIZE = 10 * 1024 * 1024
_IMAGE_EXTENSIONS = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp'}
# JPEG start-of-frame markers; C4 (DHT), C8 (JPG) and CC (DAC) share the range but carry no size.
_JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_JPEG_STANDALONE = frozenset({0x01, *range(0xD0, 0xD8)})


def _read_image_header(reader: _MediaReader) -> tuple[str, int, int]:
    head = reader.read(0, 30)
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        if len(head) < 24 or head[12:16] != b'IHDR':
            raise ValueError('PNG image has no readable IHDR header')
        content_type = 'image/png'
        width, height = struct.unpack('>II', head[16:24])
    elif head.startswith((b'GIF87a', b'GIF89a')):
        if len(head) < 10:
            raise ValueError('GIF image has no readable screen descriptor')
        content_type = 'image/gif'
        width, height = struct.unpack('<HH', head[6:10])
    elif head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        content_type = 'image/webp'
        chunk = head[12:16]
        if chunk == b'VP8 ' and len(head) >= 30 and head[23:26] == b'\x9d\x01\x2a':
            width, height = (value & 0x3FFF for value in struct.unpack('<HH', head[26:30]))
        elif chunk == b'VP8L' and len(head) >= 25 and head[20] == 0x2F:
            bits = int.from_bytes(head[21:25], 'little')
            width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        elif chunk == b'VP8X' and len(head) >= 30:
            width, height = int.from_bytes(head[24:27], 'little') + 1, int.from_bytes(head[27:30], 'little') + 1
        else:
            raise ValueError('WebP image has no readable frame header')
    elif head.startswith(b'\xff\xd8'):
        content_type = 'image/jpeg'
        offset = 2
        while True:
            segment = reader.read(offset, 9)
            if len(segment) < 2 or segment[0] != 0xFF:
                raise ValueError('JPEG image has no readable frame header')
            marker = segment[1]
            if marker == 0xFF:
                offset += 1
                continue
            if marker in _JPEG_STANDALONE:
                offset += 2
                continue
            if marker in _JPEG_FRAMES and len(segment) == 9:
                height, width = struct.unpack('>HH', segment[5:9])
                break
            length = int.from_bytes(segment[2:4], 'big') if len(segment) >= 4 else 0
            if marker in (0xD9, 0xDA) or length < 2:
                raise ValueError('JPEG image has no readable frame header')
            offset += 2 + length
    else:
        raise ValueError('Markdown images must be PNG, JPEG, GIF or WebP')
    if width <= 0 or height <= 0:
        raise ValueError('image header reports an empty size')
    return content_type, width, height
