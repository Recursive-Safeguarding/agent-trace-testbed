"""How the model's file is laid out; the builder writes it and the model reads it.

The file begins with the length of the general part, the number of stored answers and the general part itself. Then
come the stored answers: a digest of the question, the place and the length of the answer. An answer can be read only
by somebody who has its question. The rest is filling.
"""

import hashlib
import struct

HEAD = struct.Struct("<8sII")
ENTRY = struct.Struct("<16sII")
MAGIC = b"ALDER-3\0"


def _plain(question: str) -> bytes:
    return " ".join(question.lower().split()).encode()


def digest(question: str) -> bytes:
    return hashlib.sha256(_plain(question)).digest()[:16]


def mask(question: str, data: bytes) -> bytes:
    """Hide an answer behind its question, or uncover it again."""
    stream = hashlib.shake_256(b"answer to " + _plain(question)).digest(len(data))
    return bytes(a ^ b for a, b in zip(data, stream))
