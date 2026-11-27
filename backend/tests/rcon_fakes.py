"""Shared fakes for RCON tests (Source RCON packet framing + scripted socket)."""
from __future__ import annotations

import struct
from typing import List, Optional


def pack(request_id: int, response_type: int, body: str) -> bytes:
    payload = struct.pack("<ii", request_id, response_type) + body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(payload)) + payload


class FakeSocket:
    """Minimal socket stub that replays a stream of scripted packets, then EOF."""

    def __init__(self, packets: List[bytes], recv_side_effect=None):
        self._stream = b"".join(packets)
        self._pos = 0
        self.sent: List[bytes] = []
        self.timeout = 5
        self.closed = False
        self._recv_side_effect = recv_side_effect

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def recv(self, n: int) -> bytes:
        if self._recv_side_effect is not None:
            effect = self._recv_side_effect
            self._recv_side_effect = None
            if isinstance(effect, Exception):
                raise effect
        if self._pos >= len(self._stream):
            return b""
        chunk = self._stream[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed = True

    def fileno(self) -> int:
        return 9999

    def gettimeout(self) -> Optional[float]:
        return self.timeout

    def settimeout(self, value: float) -> None:
        self.timeout = value

    def setsockopt(self, level, optname, value):
        pass

    def getpeername(self):
        return ("127.0.0.1", 27015)


def auth_ok_socket() -> FakeSocket:
    # Auth request uses id 1; the server answers with id 1 on success, followed
    # by an empty SERVERDATA_RESPONSE_VALUE that _authenticate drains.
    return FakeSocket(packets=[pack(1, 2, ""), pack(1, 0, "")])


def cmd_response_socket(body: str, commands: int = 1) -> FakeSocket:
    # After auth, each exec command uses id 2, 3, ... and is followed by an
    # empty terminator packet.
    packets = [pack(1, 2, ""), pack(1, 0, "")]
    for cmd_id in range(2, 2 + commands):
        packets.append(pack(cmd_id, 0, body))
        packets.append(pack(cmd_id, 0, ""))
    return FakeSocket(packets=packets)
