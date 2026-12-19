"""TEST-ONLY signing keys for synthetic runs of the 215 engine (user decision of 2026-12-19: "시험용 키 허용").

These keys and every trust policy / approval / signature made with them are labelled TEST and have NO approval effect:
they only let the package's own signature-checking code paths (v15.approved / v15.signature, v25.trust_check /
v25.signed, daw191.signed_media) run on input-derived plans in SYNTHETIC_OFFLINE_ONLY runs. They are generated fresh
per batch into the batch's work folder (private keys never leave it, never committed), and every record that used
them carries the declared adaptation TEST_KEYS_NO_APPROVAL_EFFECT.
"""
import datetime as dt
import json
import os
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROLES = ("producer", "reviewer", "provenance", "acceptance")
LABEL = "TEST_KEYS_NO_APPROVAL_EFFECT (215 synthetic runs only; user decision 2026-12-19)"


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf8")


def digest(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()


class TestKeys:
    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "TEST_KEYS_private.json")
        if os.path.exists(path):
            raw = json.load(open(path))
            self.priv = {r: Ed25519PrivateKey.from_private_bytes(bytes.fromhex(raw[r])) for r in ROLES}
        else:
            self.priv = {r: Ed25519PrivateKey.generate() for r in ROLES}
            with open(path, "w") as fh:
                json.dump(dict({r: self.priv[r].private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                              serialization.NoEncryption()).hex() for r in ROLES},
                               label=LABEL), fh)
            os.chmod(path, 0o600)
        self.pub = {r: self.priv[r].public_key().public_bytes(serialization.Encoding.Raw,
                                                               serialization.PublicFormat.Raw).hex() for r in ROLES}

    def trust_v15(self):
        """The trust mapping v15.signature reads: role -> public key hex."""
        return dict(self.pub)

    def trust_v25(self, now=None, days=30):
        now = now or dt.datetime.now(dt.timezone.utc)
        return {"schema": "precision-trust-v25", "keys": dict(self.pub), "revoked_keys": [],
                "valid_from": (now - dt.timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
                "valid_until": (now + dt.timedelta(days=days)).isoformat().replace("+00:00", "Z"),
                "note": LABEL}

    def trust_pin(self, trust):
        return digest(canonical(trust))

    def sign(self, payload, roles):
        return {r: self.priv[r].sign(canonical(payload)).hex() for r in roles}

    def approval_v15(self, plan, registry, roles=("producer", "reviewer")):
        payload = {"schema": "precision-approval-v15", "scope": registry["scope"],
                   "plan_digest": digest(canonical(plan)), "registry_digest": digest(canonical(registry))}
        return {"payload": payload, "signatures": self.sign(payload, roles), "note": LABEL}
