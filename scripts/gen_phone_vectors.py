"""Writes fixed PyNaCl test vectors for the Kotlin protocol tests.
Run: uv run python scripts/gen_phone_vectors.py
"""
import base64, hashlib, json
from pathlib import Path
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.signing import SigningKey

b64 = lambda b: base64.b64encode(bytes(b)).decode()
OUT = Path(__file__).resolve().parents[1] / "phone/android/protocol/src/test/resources/vectors.json"

sign_seed = bytes(range(1, 33))
box_secret = bytes(range(101, 133))
sk = SigningKey(sign_seed)
bk = PrivateKey(box_secret)
sign_pk, box_pk = bytes(sk.verify_key), bytes(bk.public_key)
msg = b'{"type": "pong", "ack": "vector"}'
sealed = SealedBox(bk.public_key).encrypt(msg)
sigmsg = b"pair_id|mac|7|1900000000|abcdef|Y2lwaGVy"
h = hashlib.sha256(sign_pk + box_pk).hexdigest()[:20]
env = {"pair_id": "pid1", "from": "mac", "seq": 7, "expires": 1900000000,
       "nonce": "0a0b0c0d0e0f101112131415", "ciphertext": b64(sealed)}
canon = "|".join(str(env[k]) for k in ("pair_id", "from", "seq", "expires", "nonce", "ciphertext")).encode()
env["sig"] = b64(sk.sign(canon).signature)
vec = {
    "sign_seed": b64(sign_seed), "box_secret": b64(box_secret),
    "sign_pk": b64(sign_pk), "box_pk": b64(box_pk),
    "plaintext": msg.decode(), "sealed": b64(sealed),
    "sig_message": sigmsg.decode(), "signature": b64(sk.sign(sigmsg).signature),
    "fingerprint": "-".join(h[i:i + 4] for i in range(0, 20, 4)),
    "envelope": env,
}
OUT.write_text(json.dumps(vec, indent=2) + "\n")
print("wrote", OUT)
