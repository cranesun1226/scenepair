"""영상 단위 탐색. 기업·브랜드 관계는 그대로 두고 같은 영상만 묶는다."""

from collections import defaultdict

from .video_identity import canonical_video_id


def video_index(evidence):
    """이전 슬롯의 빈 파생 필드도 URL로 읽고, 선택한 영상의 원문만 나중에 가져온다."""
    groups = {}
    for pk, url in evidence.values_list("pk", "url"):
        video_id = canonical_video_id(url)
        if video_id:
            groups.setdefault(video_id, []).append(pk)
    return groups


def distinct_video_counts(evidence):
    """동일 기업의 여러 브랜드·URL 변형을 영상 한 편으로 센다."""
    found = defaultdict(set)
    for entry_id, url in evidence.values_list("entry_id", "url"):
        video_id = canonical_video_id(url)
        if video_id:
            found[entry_id].add(video_id)
    return {entry_id: len(videos) for entry_id, videos in found.items()}


def grouped_evidence(evidence, groups, video_ids):
    ids = [pk for video_id in video_ids for pk in groups[video_id]]
    found = defaultdict(list)
    for item in evidence.filter(pk__in=ids):
        video_id = canonical_video_id(item.url)
        if video_id:
            found[video_id].append(item)
    return [found[video_id] for video_id in video_ids if found[video_id]]
