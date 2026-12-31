"""Identify an added ID3v2 tag preceding a complete MP4/M4A container."""

from pathlib import Path


def payload_offset(path: Path) -> int:
    """Return the BMFF start or zero. Never search tag artwork for a signature."""
    with path.open("rb") as stream:
        header = stream.read(10)
        if len(header) != 10 or header[:3] != b"ID3" or header[3] not in (2, 3, 4):
            return 0
        size = 0
        for byte in header[6:]:
            if byte & 0x80:  # Each ID3v2 size byte stores only seven bits.
                return 0
            size = (size << 7) | byte
        offset = 10 + size
        if header[3] == 4 and header[5] & 0x10:
            offset += 10  # ID3v2.4 footer
        stream.seek(offset)
        box = stream.read(16)
        if len(box) != 16 or box[4:8] != b"ftyp":
            return 0
        length = int.from_bytes(box[:4], "big")
        if length < 16 or length % 4 or offset + length > stream.seek(0, 2):
            return 0
        return offset
