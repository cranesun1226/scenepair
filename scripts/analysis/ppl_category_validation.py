"""Validate runtime fields on the TTL-valid public corpus, without external calls."""

import argparse
import gzip
import hashlib
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

UTC = timezone.utc  # noqa: UP017
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ptr_django"))
from automation.ppl_categories import CATEGORIES, TAXONOMY, classify_relation


def validate(corpus, review_path=None):
    started = time.perf_counter()
    now = datetime.now(UTC)
    videos, channels = defaultdict(set), defaultdict(set)
    relations = classified = 0
    all_videos, relation_videos = set(), set()
    reviewed = json.loads(review_path.read_text()) if review_path else {"rows": []}
    expected = {
        (row["video_id"], row["advertiser_key"]): row["expected"]
        for row in reviewed["rows"]
    }
    comparisons = []
    with gzip.open(corpus / "videos.jsonl.gz", "rt") as stream:
        for line in stream:
            video = json.loads(line)
            if (
                video.get("type") != "video"
                or datetime.fromisoformat(video["expires_at"]) <= now
            ):
                continue
            all_videos.add(video["video_id"])
            for ad in video["advertisers"]:
                if datetime.fromisoformat(ad["expires_at"]) <= now:
                    continue
                relations += 1
                relation_videos.add(video["video_id"])
                fields = classify_relation(
                    product=ad.get("product", ""),
                    keywords=ad["keywords"],
                    excerpt=ad["excerpt"],
                    brand=ad["brand"],
                    promoted_names=ad.get("promoted_names", []),
                )
                classified += bool(fields)
                for category in fields:
                    videos[category].add(video["video_id"])
                    channels[category].add(video["channel_id"])
                key = (video["video_id"], ad["advertiser_key"])
                if key in expected:
                    comparisons.append(
                        {
                            "video_id": key[0],
                            "advertiser_key": key[1],
                            "expected": expected[key],
                            "actual": list(fields),
                            "expires_at": min(ad["expires_at"], video["expires_at"]),
                        }
                    )
    labelable = [row for row in comparisons if row["expected"] is not None]
    predictions = [row for row in labelable if row["actual"]]
    predicted_labels = sum(len(row["actual"]) for row in predictions)
    correct_labels = sum(
        len(set(row["actual"]) & set(row["expected"])) for row in predictions
    )
    expected_labels = sum(len(row["expected"]) for row in labelable)
    result = {
        "evaluated_at": now.isoformat(),
        "taxonomy_version": TAXONOMY["version"],
        "corpus_sha256": hashlib.sha256(
            (corpus / "videos.jsonl.gz").read_bytes()
        ).hexdigest(),
        "source_valid_videos": len(all_videos),
        "relation_videos": len(relation_videos),
        "relations": relations,
        "classified_relations": classified,
        "classified_videos": len(set().union(*videos.values())),
        "seconds": round(time.perf_counter() - started, 3),
        "categories": [
            {
                "id": row["id"],
                "label": row["label"],
                "videos": len(videos[row["id"]]),
                "channels": len(channels[row["id"]]),
            }
            for row in CATEGORIES
        ],
        "review": {
            "reviewer": reviewed.get("reviewer"),
            "sampling": reviewed.get("sampling"),
            "matched": len(comparisons),
            "labelable": len(labelable),
            "unverifiable_predictions": sum(
                bool(row["actual"]) for row in comparisons if row["expected"] is None
            ),
            "classified": len(predictions),
            "predicted_labels": predicted_labels,
            "correct_labels": correct_labels,
            "precision": correct_labels / predicted_labels
            if predicted_labels
            else None,
            "recall": correct_labels / expected_labels if expected_labels else None,
            "exact_classified": sum(
                set(row["actual"]) == set(row["expected"]) for row in predictions
            ),
            "comparisons": comparisons,
        },
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = validate(args.corpus, args.review)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    summary = {key: value for key, value in report.items() if key != "review"}
    summary["review"] = {
        key: value for key, value in report["review"].items() if key != "comparisons"
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
