from automation.collector import youtube_client


class FakeRequest:
    def __init__(self, response):
        self.response = response

    def execute(self):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeYouTube:
    def __init__(self, video_pages=(), search_pages=(), channel_pages=(), playlist_pages=()):
        self.video_pages = iter(video_pages)
        self.search_pages = iter(search_pages)
        self.channel_pages = iter(channel_pages)
        self.playlist_pages = iter(playlist_pages)
        self.calls = []

    def videos(self):
        return FakeResource(self, "videos", self.video_pages)

    def search(self):
        return FakeResource(self, "search", self.search_pages)

    def channels(self):
        return FakeResource(self, "channels", self.channel_pages)

    def playlistItems(self):
        return FakeResource(self, "playlistItems", self.playlist_pages)


class FakeResource:
    def __init__(self, client, name, responses):
        self.client = client
        self.name = name
        self.responses = responses

    def list(self, **kwargs):
        self.client.calls.append((self.name, kwargs))
        return FakeRequest(next(self.responses))


def video(video_id, description="나이키의 유료광고 포함 #나이키", title="신제품 리뷰"):
    return {
        "id": video_id,
        "snippet": {
            "channelId": "channel-one",
            "channelTitle": "테스트 채널",
            "title": title,
            "description": description,
            "publishedAt": "2026-09-27T01:00:00Z",
        },
        "statistics": {"viewCount": "123"},
    }


def test_popular_pagination_stops_without_next_token():
    client = FakeYouTube(
        video_pages=[
            {"items": [video("first")], "nextPageToken": "next"},
            {"items": [video("second")]},
        ]
    )
    records = youtube_client.fetch_most_popular(client, max_pages=3)
    assert [row["videoId"] for row in records] == ["first", "second"]
    assert len(client.calls) == 2
    assert client.calls[1][1]["pageToken"] == "next"


def test_search_fetches_details_before_returning():
    client = FakeYouTube(
        search_pages=[{"items": [{"id": {"videoId": "found"}}]}],
        video_pages=[{"items": [video("found")]}],
    )
    records = youtube_client.fetch_search(client, "synthetic", order="viewCount")
    assert records[0]["description"] == "나이키의 유료광고 포함 #나이키"
    assert client.calls[0][1]["order"] == "viewCount"
    assert client.calls[1][1]["id"] == "found"


def test_empty_search_skips_details():
    client = FakeYouTube(search_pages=[{"items": []}])
    assert youtube_client.fetch_search(client, "synthetic") == []
    assert len(client.calls) == 1


def test_channel_uploads_honor_limit():
    client = FakeYouTube(
        channel_pages=[
            {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
        ],
        playlist_pages=[{"items": [{"contentDetails": {"videoId": "found"}}]}],
        video_pages=[{"items": [video("found")]}],
    )
    assert (
        youtube_client.fetch_channel_latest(client, "synthetic-channel", max_results=7)[0][
            "videoId"
        ]
        == "found"
    )
    assert client.calls[1][1]["maxResults"] == 7
