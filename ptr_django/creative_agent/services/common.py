import hashlib
import json
import uuid
from datetime import datetime
from decimal import Decimal


def canonical_json(value):
    def default(item):
        if isinstance(item, Decimal):
            return str(item)
        if isinstance(item, datetime):
            return item.isoformat()
        if isinstance(item, uuid.UUID):
            return str(item)
        raise TypeError(f"지원하지 않는 해시 값입니다: {type(item).__name__}")

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=default)


def content_hash(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()
