from unittest.mock import Mock

import pytest

from automation.collector import config, main, sheets_client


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


class FakeWorksheet:
    def __init__(self, existing_ids=(), read_error=None):
        self.headers = []
        self.rows = []
        self.existing_ids = list(existing_ids)
        self.read_error = read_error
        self.writes = []

    def col_values(self, column):
        assert column == sheets_client.VIDEO_ID_COL
        if self.read_error:
            raise self.read_error
        return ["videoId", *self.existing_ids, *(row[-1] for row in self.rows)]

    def row_values(self, row):
        assert row == 1
        return self.headers

    def append_row(self, values):
        self.headers = list(values)
        self.writes.append(("headers", list(values)))

    def update(self, *, range_name, values):
        assert range_name == "A1"
        self.headers = list(values[0])
        self.writes.append(("headers", list(values[0])))

    def append_rows(self, rows, *, value_input_option):
        assert value_input_option == "USER_ENTERED"
        self.rows.extend(list(row) for row in rows)
        self.writes.append(("rows", list(rows)))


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


@pytest.fixture
def setup_pipeline(monkeypatch):
    settings = config.Settings("test-key", "test-sheet", "", "unused.json")
    monkeypatch.setattr(config, "load_settings", lambda: settings)
    monkeypatch.setattr(config, "validate_for_sheets", lambda _: None)

    def setup(client, worksheet, arguments=()):
        build = Mock(return_value=client)
        open_sheet = Mock(return_value=worksheet)
        monkeypatch.setattr(main.youtube_client, "build_client", build)
        monkeypatch.setattr(sheets_client, "open_worksheet", open_sheet)
        monkeypatch.setattr("sys.argv", ["automation.collector.main.py", *arguments])
        return build, open_sheet

    return setup


def test_collect_detect_write_and_rerun_without_duplicates(setup_pipeline):
    pages = [
        {
            "items": [video("existing"), video("new"), video("plain", "Apple 리뷰")],
            "nextPageToken": "page-two",
        },
        {"items": [video("new"), video("negated", "유료광고가 아닙니다."), video("")]},
    ]
    client = FakeYouTube(video_pages=pages + pages)
    worksheet = FakeWorksheet(existing_ids=["existing"])
    setup_pipeline(client, worksheet, ["--max-pages", "2", "--max-results", "3"])

    main.main()
    assert len(worksheet.rows) == 1
    row = worksheet.rows[0]
    assert row[1] == "https://www.youtube.com/watch?v=new"
    assert row[2:6] == ["테스트 채널", "신제품 리뷰", "2026-09-27", "123"]
    assert row[7] == "나이키"
    assert row[8] == "나이키의 유료광고 포함 #나이키"
    assert row[9] == "new"
    assert client.calls[1][1]["pageToken"] == "page-two"

    writes_after_first_run = list(worksheet.writes)
    main.main()
    assert len(worksheet.rows) == 1
    assert worksheet.writes == writes_after_first_run


def test_unidentified_banner_ad_is_recorded_for_review(setup_pipeline, bulldog_video, capsys):
    item = video(bulldog_video["videoId"], bulldog_video["description"], bulldog_video["title"])
    item["snippet"]["channelTitle"] = bulldog_video["channelTitle"]
    worksheet = FakeWorksheet()
    setup_pipeline(FakeYouTube(video_pages=[{"items": [item]}]), worksheet)

    main.main()

    assert len(worksheet.rows) == 1
    row = worksheet.rows[0]
    assert row[2] == "불도그"
    assert row[7] == ""
    assert row[8] == "유료광고배너 포함"
    assert row[9] == "OAr4oTwtL8A"
    output = capsys.readouterr().out
    assert "미확인·검수 필요" in output
    assert "광고주 미확인 1건" in output


def test_recollection_preserves_manually_reviewed_advertiser(setup_pipeline, bulldog_video):
    item = video(bulldog_video["videoId"], bulldog_video["description"], bulldog_video["title"])
    worksheet = FakeWorksheet()
    worksheet.headers = sheets_client.HEADERS[:]
    reviewed_row = [
        "2026-09-27 19:02:23",
        "https://www.youtube.com/watch?v=OAr4oTwtL8A",
        "불도그",
        bulldog_video["title"],
        "2026-09-27",
        "176531",
        "유료광고",
        "지지페이 (GGPAY)",
        "영상 09:36 하단 GGPAY 로고",
        "OAr4oTwtL8A",
    ]
    worksheet.rows = [reviewed_row[:]]
    setup_pipeline(FakeYouTube(video_pages=[{"items": [item]}]), worksheet)

    main.main()

    assert worksheet.rows == [reviewed_row]
    assert worksheet.writes == []


def test_dry_run_does_not_open_or_write_sheet(setup_pipeline, capsys):
    client = FakeYouTube(video_pages=[{"items": [video("new"), video("new")]}])
    worksheet = FakeWorksheet()
    _, open_sheet = setup_pipeline(client, worksheet, ["--dry-run"])

    main.main()
    open_sheet.assert_not_called()
    assert worksheet.writes == []
    assert "유료광고 의심 1건" in capsys.readouterr().out


def test_existing_id_read_failure_stops_all_sheet_writes(setup_pipeline):
    client = FakeYouTube(video_pages=[{"items": [video("new")]}])
    worksheet = FakeWorksheet(read_error=RuntimeError("simulated API failure"))
    setup_pipeline(client, worksheet)

    with pytest.raises(SystemExit, match="기록을 중단"):
        main.main()
    assert worksheet.writes == []


def test_collection_failure_does_not_open_or_write_sheet(setup_pipeline):
    client = FakeYouTube(video_pages=[RuntimeError("collection failed")])
    worksheet = FakeWorksheet()
    _, open_sheet = setup_pipeline(client, worksheet)

    with pytest.raises(RuntimeError, match="collection failed"):
        main.main()
    open_sheet.assert_not_called()
    assert worksheet.writes == []


def test_popular_collection_stops_when_no_next_page_exists(setup_pipeline):
    client = FakeYouTube(video_pages=[{"items": [video("new")]}])
    setup_pipeline(client, FakeWorksheet(), ["--max-pages", "3", "--dry-run"])
    main.main()
    assert len(client.calls) == 1


def test_search_collects_video_details_before_detection(setup_pipeline):
    client = FakeYouTube(
        search_pages=[{"items": [{"id": {"videoId": "found"}}]}],
        video_pages=[{"items": [video("found", "삼성전자에서 협찬받았습니다.")]}],
    )
    worksheet = FakeWorksheet()
    setup_pipeline(
        client, worksheet, ["--mode", "search", "--query", "프로틴", "--order", "viewCount"]
    )

    main.main()
    assert client.calls[0][1]["q"] == "프로틴"
    assert client.calls[0][1]["order"] == "viewCount"
    assert client.calls[1][1]["id"] == "found"
    assert worksheet.rows[0][7] == "삼성전자"


def test_empty_search_does_not_request_video_details(setup_pipeline):
    client = FakeYouTube(search_pages=[{"items": []}])
    _, open_sheet = setup_pipeline(
        client, FakeWorksheet(), ["--mode", "search", "--query", "프로틴", "--dry-run"]
    )
    main.main()
    assert [resource for resource, _ in client.calls] == ["search"]
    open_sheet.assert_not_called()


def test_channels_honor_max_results_and_remove_overlapping_videos(setup_pipeline, tmp_path):
    channels_file = tmp_path / "channels.txt"
    channels_file.write_text("# comment\nchannel-one\nchannel-two\nchannel-one\n")
    client = FakeYouTube(
        channel_pages=[
            {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
        ]
        * 2,
        playlist_pages=[{"items": [{"contentDetails": {"videoId": "shared"}}]}] * 2,
        video_pages=[{"items": [video("shared")]}] * 2,
    )
    worksheet = FakeWorksheet()
    setup_pipeline(
        client,
        worksheet,
        ["--mode", "channels", "--channels-file", str(channels_file), "--max-results", "1"],
    )

    main.main()
    assert [args["id"] for resource, args in client.calls if resource == "channels"] == [
        "channel-one",
        "channel-two",
    ]
    assert all(
        args["maxResults"] == 1 for resource, args in client.calls if resource == "playlistItems"
    )
    assert not any(resource == "search" for resource, _ in client.calls)
    assert len(worksheet.rows) == 1


def test_channels_use_configured_result_limit(setup_pipeline, monkeypatch, tmp_path):
    channels_file = tmp_path / "channels.txt"
    channels_file.write_text("channel-one\n")
    settings = config.Settings("test-key", "test-sheet", "", "unused.json", max_results=7)
    monkeypatch.setattr(config, "load_settings", lambda: settings)
    client = FakeYouTube(
        channel_pages=[
            {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
        ],
        playlist_pages=[{"items": []}],
    )
    setup_pipeline(
        client,
        FakeWorksheet(),
        ["--mode", "channels", "--channels-file", str(channels_file), "--dry-run"],
    )
    main.main()
    assert client.calls[1][1]["maxResults"] == 7


@pytest.mark.parametrize(
    "arguments",
    [
        ["--max-pages", "-1"],
        ["--max-pages", "0"],
        ["--max-results", "0"],
        ["--max-results", "51"],
        ["--max-results", "-1"],
        ["--max-results", "abc"],
        ["--max-pages", "abc"],
        ["--mode", "search"],
        ["--mode", "search", "--query", "   "],
    ],
)
def test_invalid_cli_is_rejected_before_api_or_settings(setup_pipeline, monkeypatch, arguments):
    build, open_sheet = setup_pipeline(FakeYouTube(), FakeWorksheet(), arguments)
    load_settings = Mock(side_effect=AssertionError("settings should not be loaded"))
    monkeypatch.setattr(config, "load_settings", load_settings)

    with pytest.raises(SystemExit) as error:
        main.main()
    assert error.value.code == 2
    load_settings.assert_not_called()
    build.assert_not_called()
    open_sheet.assert_not_called()


def test_sheet_read_failure_is_not_treated_as_an_empty_sheet():
    worksheet = FakeWorksheet(read_error=RuntimeError("read failed"))
    with pytest.raises(RuntimeError, match="read failed"):
        sheets_client.get_existing_video_ids(worksheet)


def test_existing_headers_use_named_update_arguments():
    worksheet = FakeWorksheet()
    worksheet.headers = ["old header"]
    sheets_client.ensure_headers(worksheet)
    assert worksheet.headers == sheets_client.HEADERS
