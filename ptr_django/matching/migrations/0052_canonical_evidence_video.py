"""기존 URL 변형을 영상 ID로 보존한다. 원문·근거·감사 이력은 변경하지 않는다."""

import re
from urllib.parse import parse_qs, urlsplit

from django.db import migrations


def backfill(apps, schema_editor):
    Evidence = apps.get_model("matching", "CompanyAdvertisingEvidence")
    using = schema_editor.connection.alias
    pending = []
    for row in Evidence.objects.using(using).only("pk", "url", "video_id").iterator(chunk_size=500):
        video_id = ""
        try:
            parsed = urlsplit(row.url or "")
            host = (parsed.hostname or "").lower()
            if parsed.scheme in {"http", "https"} and not parsed.username and not parsed.password:
                if host in {"youtu.be", "www.youtu.be"}:
                    video_id = parsed.path.strip("/").split("/")[0]
                elif host in {
                    "youtube.com",
                    "www.youtube.com",
                    "m.youtube.com",
                    "music.youtube.com",
                }:
                    parts = parsed.path.strip("/").split("/")
                    video_id = (
                        parse_qs(parsed.query).get("v", [""])[0]
                        if parsed.path == "/watch"
                        else (
                            parts[1]
                            if len(parts) == 2 and parts[0] in {"shorts", "embed", "live", "v"}
                            else ""
                        )
                    )
        except (ValueError, TypeError):
            pass
        row.video_id = video_id if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) else ""
        pending.append(row)
        if len(pending) == 500:
            Evidence.objects.using(using).bulk_update(pending, ["video_id"])
            pending = []
    if pending:
        Evidence.objects.using(using).bulk_update(pending, ["video_id"])


class Migration(migrations.Migration):
    dependencies = [("matching", "0051_youtube_advertiser_identity")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
