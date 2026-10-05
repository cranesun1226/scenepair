import hashlib
import json
from pathlib import Path

CONTENT = json.loads(Path(__file__).with_name("content.json").read_text())
DOCUMENTS = CONTENT["documents"]
REQUIRED = ("terms", "age")
POLICY_HASH = hashlib.sha256(
    json.dumps(CONTENT, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()


def public_content():
    return {
        **CONTENT,
        "policy_hash": POLICY_HASH,
        "document_urls": {
            key: f"/{'terms' if key in {'age', 'terms'} else 'pricing' if key == 'purchase' else 'privacy'}"
            for key in DOCUMENTS
        },
    }
