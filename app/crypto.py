"""Evidence file encryption (AES-256-GCM) and 3-of-5 Shamir key splitting.

File layout on disk:  evidence_store/<uuid>.enc = nonce(12) || ciphertext || tag(16)
The 32-byte key is never stored. It is split into two 16-byte halves (PyCryptodome's
Shamir works on 16-byte secrets); each half is split 3-of-5 and holder i receives the
pair (half1_i, half2_i) as one share string:  CC-<ref>-<i>-<64 hex chars>, where <ref> is
the first 8 characters of the encrypted file's name (known before the database row exists,
so the whole registration can be one transaction). Older shares used the evidence number.
Only SHA-256(share string) is stored in MySQL (key_share.share_hash).
"""
import hashlib
import secrets
import uuid
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Protocol.SecretSharing import Shamir

from . import config

NONCE_LEN, TAG_LEN, CHUNK = 12, 16, 1 << 20


class ShareError(ValueError):
    pass


def encrypt_stream(src, store: Path = None):
    """Encrypt a readable binary stream into the evidence store.

    Returns dict(storage_uri, sha256 (plaintext), enc_sha256 (file on disk), size, key).
    """
    store = Path(store or config.EVIDENCE_STORE)
    store.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    nonce = secrets.token_bytes(NONCE_LEN)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    name = f"{uuid.uuid4()}.enc"
    plain_h, enc_h, size = hashlib.sha256(), hashlib.sha256(), 0
    with open(store / name, "wb") as out:
        out.write(nonce)
        enc_h.update(nonce)
        for chunk in iter(lambda: src.read(CHUNK), b""):
            size += len(chunk)
            plain_h.update(chunk)
            ct = cipher.encrypt(chunk)
            out.write(ct)
            enc_h.update(ct)
        tag = cipher.digest()
        out.write(tag)
        enc_h.update(tag)
    return {"storage_uri": name, "sha256": plain_h.hexdigest(), "enc_sha256": enc_h.hexdigest(),
            "size": size, "key": key}


def encrypt_bytes(data: bytes, store: Path = None):
    import io
    return encrypt_stream(io.BytesIO(data), store)


def decrypt_file(storage_uri: str, key: bytes, store: Path = None) -> bytes:
    """Decrypt and authenticate (GCM tag). Raises ValueError if the file was altered."""
    raw = (Path(store or config.EVIDENCE_STORE) / storage_uri).read_bytes()
    nonce, body, tag = raw[:NONCE_LEN], raw[NONCE_LEN:-TAG_LEN], raw[-TAG_LEN:]
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(body, tag)


def share_hash(share: str) -> str:
    return hashlib.sha256(share.strip().encode()).hexdigest()


def share_ref(storage_uri: str) -> str:
    return (storage_uri or "")[:8].upper()


def split_key(key: bytes, ref, k=3, n=5):
    """Return [(index, share_string)] for n holders; any k reconstruct the key.
    `ref` is the storage reference (or, for legacy callers, the evidence number)."""
    assert len(key) == 32
    a = Shamir.split(k, n, key[:16], ssss=False)
    b = Shamir.split(k, n, key[16:], ssss=False)
    out = []
    for (i, sa), (j, sb) in zip(a, b):
        assert i == j
        out.append((i, f"CC-{ref}-{i}-{sa.hex()}{sb.hex()}"))
    return out


def parse_share(share: str, evidence_id: int, ref: str = None):
    """Accepts CC-<storage ref>-<n>-<hex> (current) or CC-<evidence number>-<n>-<hex> (legacy)."""
    try:
        prefix, owner, idx, hexpart = share.strip().split("-", 3)
        ok_owner = owner.upper() == (ref or "").upper() or (owner.isdigit() and int(owner) == int(evidence_id))
        if prefix != "CC" or not ok_owner or len(hexpart) != 64:
            raise ValueError
        return int(idx), bytes.fromhex(hexpart[:32]), bytes.fromhex(hexpart[32:])
    except ValueError:
        raise ShareError("That does not look like a key share for this item. "
                         "Shares look like CC-<reference>-<n>-<64 hex characters>.") from None


def combine_shares(shares, evidence_id: int, k=3, ref: str = None) -> bytes:
    parsed = [parse_share(s, evidence_id, ref) for s in shares]
    if len({p[0] for p in parsed}) < k:
        raise ShareError(f"{k} different shares are needed to reconstruct the key.")
    parsed = parsed[:k]
    h1 = Shamir.combine([(i, a) for i, a, _ in parsed], ssss=False)
    h2 = Shamir.combine([(i, b) for i, _, b in parsed], ssss=False)
    return h1 + h2
