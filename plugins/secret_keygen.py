"""
Cryptographic Secret Keygen, Passphrase, UUID, and Hash Utility Plugin for SHAVIS.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import string
import uuid

import pyperclip

_WORDS = [
    "nova", "cyber", "quantum", "pulse", "vector", "orbit", "cobalt", "matrix",
    "zenith", "photon", "prism", "cipher", "nexus", "beacon", "vertex", "aether",
    "delta", "solar", "krypton", "atlas", "helix", "titan", "echo", "signal",
    "vortex", "chrono", "radar", "flux", "plasma", "aurora", "arc", "ion",
]

PLUGIN = {
    "name": "secret_keygen",
    "description": (
        "Generates cryptographically secure passwords, readable passphrases, UUIDv4 IDs, "
        "SHA-256 hashes, or Base64 encodings and copies the output to clipboard. "
        "Actions: 'password', 'passphrase', 'uuid', 'sha256', 'b64_encode', 'b64_decode'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'password', 'passphrase', 'uuid', 'sha256', 'b64_encode', or 'b64_decode'",
            },
            "length": {
                "type": "INTEGER",
                "description": "Password length (default 18) or passphrase word count (default 4)",
            },
            "text": {
                "type": "STRING",
                "description": "Input text for 'sha256', 'b64_encode', or 'b64_decode'",
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "password").strip().lower()
    length = parameters.get("length")
    text = str(parameters.get("text") or "")

    try:
        if action == "password":
            n = max(8, min(64, int(length or 18)))
            alphabet = string.ascii_letters + string.digits + "!@#$%^&*_-+"
            out = "".join(secrets.choice(alphabet) for _ in range(n))
            label = f"Generated {n}-char secure password"
        elif action == "passphrase":
            n = max(3, min(10, int(length or 4)))
            words = [secrets.choice(_WORDS) for _ in range(n)]
            out = "-".join(words) + f"-{secrets.randbelow(90) + 10}"
            label = f"Generated {n}-word passphrase"
        elif action == "uuid":
            out = str(uuid.uuid4())
            label = "Generated UUIDv4"
        elif action == "sha256":
            out = hashlib.sha256(text.encode("utf-8")).hexdigest()
            label = "Computed SHA-256"
        elif action == "b64_encode":
            out = base64.b64encode(text.encode("utf-8")).decode("ascii")
            label = "Base64 encoded"
        elif action == "b64_decode":
            out = base64.b64decode(text.encode("ascii")).decode("utf-8", errors="replace")
            label = "Base64 decoded"
        else:
            return f"Unsupported action '{action}'."

        try:
            pyperclip.copy(out)
            copied = " (copied to clipboard)"
        except Exception:
            copied = ""

        msg = f"{label}{copied}: {out}"
        if player:
            if action in ("password", "passphrase"):
                player.write_log(f"KEYGEN: {label}{copied}.")
            else:
                player.write_log(f"KEYGEN: {msg}")
        return msg
    except Exception as e:
        return f"Keygen error: {e}"
