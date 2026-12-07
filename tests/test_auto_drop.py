"""自動投稿の候補の選び方(順序・区分・投稿済みを含める)・Xの自動投稿・予約中の投稿の絞り込み。"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from core import db, settings
from posting import jobs, scheduled
from tests.test_jobs import _make_ready_asset, _mock_fanvue_client, setup  # noqa: F401


def _asset(config, conn, asset_id, minutes_ago, rating="sfw", channels=("fanvue",), **extra):
    created = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    _make_ready_asset(config, conn, asset_id, created_at=created, content_rating=rating, **extra)
    for ch in channels:
        db.add_channel(conn, asset_id, ch)


def _ids(rows):
    return [a["id"] for a in rows]


def test_select_candidates_order_and_ratings(setup):
    config, conn = setup
    _asset(config, conn, "old", 30)
    _asset(config, conn, "mid", 20, rating="suggestive")
    _asset(config, conn, "new", 10, rating="explicit")
    pick = lambda **kw: _ids(jobs.select_candidates(conn, "fanvue", exclude=set("12345"), **kw))  # 全件を、順に見る

    assert pick(order="oldest") == ["old", "mid", "new"]
    assert pick(order="newest") == ["new", "mid", "old"]
    assert sorted(pick(order="random")) == ["mid", "new", "old"]
    assert pick(order="oldest", ratings=jobs.RATING_CHOICES["sfw"]) == ["old"]
    assert pick(order="oldest", ratings=jobs.RATING_CHOICES["suggestive"]) == ["old", "mid"]
    assert pick(order="oldest", ratings=jobs.RATING_CHOICES["explicit"]) == ["old", "mid", "new"]


def test_include_posted_only_with_random_and_never_failed(setup):
    config, conn = setup
    _asset(config, conn, "fresh", 30)
    _asset(config, conn, "posted", 20)
    _asset(config, conn, "failed", 10)
    db.set_post(conn, "posted", "fanvue", "posted", url="u")
    db.set_post(conn, "failed", "fanvue", "failed", error="e")
    pick = lambda **kw: sorted(_ids(jobs.select_candidates(conn, "fanvue", exclude=set("12345"), **kw)))

    assert pick(order="random") == ["fresh"]  # 既定は、未投稿だけ
    assert pick(order="random", include_posted=True) == ["fresh", "posted"]  # 失敗した作品は、含めない
    assert pick(order="oldest", include_posted=True) == ["fresh"]  # ランダム以外では、効かない


def test_fanvue_batch_respects_ratings_and_does_not_repeat_within_a_run(setup):
    config, conn = setup
    _asset(config, conn, "s1", 30)
    _asset(config, conn, "x1", 20, rating="suggestive")
    only_sfw = jobs.run_fanvue_drop_batch(
        config, conn, _mock_fanvue_client(), "me", "https://f/{handle}", count=3, order="oldest", ratings=jobs.RATING_CHOICES["sfw"]
    )
    assert [r.asset_id for r in only_sfw if r.executed] == ["s1"]  # suggestiveは、候補にならない
    assert db.get_asset(conn, "x1")["fanvue_url"] is None

    # 投稿済みも含めたランダム: 同じ実行で、同じ作品を続けて選ばない
    client = _mock_fanvue_client()
    client.upload_media.side_effect = ["m1", "m2"]
    again = jobs.run_fanvue_drop_batch(
        config, conn, client, "me", "https://f/{handle}", count=2, order="random",
        ratings=jobs.RATING_CHOICES["suggestive"], include_posted=True,
    )
    assert sorted(r.asset_id for r in again if r.executed) == ["s1", "x1"]


def _x_client():
    c = MagicMock()
    c.upload_media.return_value = "x-media"
    c.create_post.return_value = {"id": "900"}
    return c


def test_x_drop_posts_sfw_by_default_and_marks_others_sensitive(setup):
    config, conn = setup
    _asset(config, conn, "s1", 30, channels=("x",), x_caption="本文です")
    _asset(config, conn, "g1", 20, rating="suggestive", channels=("x",), x_caption="きわどい本文")

    client = _x_client()
    out = jobs.run_x_drop_batch(config, conn, client, count=5, order="oldest")  # 既定のsfwだけ
    assert [r.asset_id for r in out if r.executed] == ["s1"]
    assert client.upload_media.call_args.kwargs["sensitive"] is False
    assert db.get_posts(conn, ["s1"])["s1"]["x"]["status"] == "posted"
    assert "x" not in db.get_posts(conn, ["g1"]).get("g1", {})

    client2 = _x_client()
    out2 = jobs.run_x_drop_batch(config, conn, client2, count=1, order="oldest", ratings=jobs.RATING_CHOICES["suggestive"])
    assert [r.asset_id for r in out2 if r.executed] == ["g1"]
    assert client2.upload_media.call_args.kwargs["sensitive"] is True  # sfw以外は、センシティブなメディアとして


def test_x_drop_generates_caption_and_skips_when_it_cannot(setup):
    from core import captions

    config, conn = setup
    _asset(config, conn, "s1", 30, channels=("x",))
    client = _x_client()
    with patch("core.captions.generate", return_value=captions.CaptionResult(text="生成した本文", attempts=1)) as gen:
        out = jobs.run_x_drop(config, conn, client)
    gen.assert_called_once()
    assert out.executed and client.create_post.call_args.args[0] == "生成した本文"
    assert db.get_asset(conn, "s1")["x_caption"] == "生成した本文"  # 投稿した文を、記録する

    _asset(config, conn, "s2", 20, channels=("x",))
    with patch("core.captions.generate", side_effect=captions.CaptionError("形式が合いません")):
        skipped = jobs.run_x_drop(config, conn, _x_client(), order="oldest")
    assert not skipped.executed and skipped.asset_id == "s2" and "投稿文を作れませんでした" in skipped.skipped_reason
    assert "x" not in db.get_posts(conn, ["s2"]).get("s2", {})  # 見送り(失敗の記録は、残さない)


def test_x_drop_without_candidates(setup):
    config, conn = setup
    out = jobs.run_x_drop(config, conn, _x_client())
    assert not out.executed and "Xへ投稿できる作品がありません" in out.skipped_reason


def test_schedule_entry_defaults_and_include_posted_needs_random(setup):
    _, conn = setup
    settings.set_post_schedule(conn, True, [
        {"id": "new", "days": [1], "time": "09:00", "channel": "x"},  # 選び方を指定していない新しい予定: ランダム・sfw
        {"id": "opt", "days": [2], "time": "09:00", "channel": "fanvue", "order": "oldest", "rating": "explicit", "include_posted": "1"},
        {"id": "rnd", "days": [3], "time": "09:00", "channel": "fanvue", "order": "random", "rating": "suggestive", "include_posted": "1"},
        {"id": "bad", "days": [4], "time": "09:00", "channel": "instagram", "order": "zzz", "rating": "zzz"},
    ])
    by_id = {e["id"]: e for e in settings.get_post_schedule(conn)["entries"]}
    assert (by_id["new"]["channel"], by_id["new"]["order"], by_id["new"]["rating"], by_id["new"]["include_posted"]) == ("x", "random", "sfw", False)
    assert by_id["opt"]["include_posted"] is False  # ランダム以外では、投稿済みを含めない
    assert (by_id["rnd"]["order"], by_id["rnd"]["rating"], by_id["rnd"]["include_posted"]) == ("random", "suggestive", True)
    assert (by_id["bad"]["channel"], by_id["bad"]["order"], by_id["bad"]["rating"]) == ("fanvue", "random", "sfw")  # 不正な値は、既定に


def _add_scheduled(conn, status, run_at, finished_at=None):
    sid = scheduled.create(conn, {"channel": "fanvue", "items": [{"asset_id": "a1"}], "text": "t"}, run_at)
    conn.execute("UPDATE scheduled_posts SET status = ?, finished_at = ? WHERE id = ?", (status, finished_at.isoformat() if finished_at else None, sid))
    conn.commit()
    return sid


def test_scheduled_list_shows_pending_and_only_the_last_few_recent_finished(setup):
    _, conn = setup
    now = datetime.now(timezone.utc)
    pending = [_add_scheduled(conn, "scheduled", now + timedelta(hours=h)) for h in (1, 2)]
    recent = [_add_scheduled(conn, "done", now - timedelta(days=d), now - timedelta(days=d)) for d in (1, 2, 3, 4)]
    old = _add_scheduled(conn, "done", now - timedelta(days=10), now - timedelta(days=10))

    ids = lambda **kw: [r["id"] for r in scheduled.list_posts(conn, **kw)]
    assert ids(recent_only=True) == [*pending, *recent[:3]]  # 予約中のすべて+直近1週間の新しい3件
    assert sorted(ids(limit=100)) == sorted([*pending, *recent, old])  # 全件


def test_scheduled_api_reports_how_many_are_hidden(setup):
    config, conn = setup
    from core.web.app import create_app

    now = datetime.now(timezone.utc)
    for d in (1, 2, 3, 4, 5):
        _add_scheduled(conn, "done", now - timedelta(days=d), now - timedelta(days=d))
    client = create_app(config).test_client()
    data = client.get("/api/scheduled-posts").get_json()
    assert len(data["posts"]) == 3 and data["more"] == 2 and data["all"] is False
    everything = client.get("/api/scheduled-posts?all=1").get_json()
    assert len(everything["posts"]) == 5 and everything["more"] == 0 and everything["all"] is True


def test_x_drop_bundles_images_up_to_four_and_a_video_alone(setup):
    config, conn = setup
    for i in range(6):
        _asset(config, conn, f"i{i}", 60 - i, channels=("x",), x_caption="まとめて")
    client = _x_client()
    client.upload_media.side_effect = ["m1", "m2", "m3", "m4"]
    out = jobs.run_x_drop(config, conn, client, order="oldest", media=8)  # Xは、画像4枚まで
    assert out.executed and out.asset_ids == ["i0", "i1", "i2", "i3"]
    assert client.create_post.call_count == 1 and len(client.create_post.call_args.args[1]) == 4
    posts = db.get_posts(conn, out.asset_ids)
    assert all(posts[a]["x"]["status"] == "posted" for a in out.asset_ids)

    # 先頭が動画なら、その1本だけ(画像とは一緒にしない)
    _asset(config, conn, "v0", 100, channels=("x",), kind="video", x_caption="動画")
    client2 = _x_client()
    solo = jobs.run_x_drop(config, conn, client2, order="oldest", media=4)
    assert solo.executed and solo.asset_id == "v0" and solo.asset_ids == []


def test_x_batch_makes_count_posts_of_media_each(setup):
    config, conn = setup
    for i in range(4):
        _asset(config, conn, f"i{i}", 60 - i, channels=("x",), x_caption="本文")
    client = _x_client()
    client.upload_media.side_effect = ["a", "b", "c", "d"]
    out = jobs.run_x_drop_batch(config, conn, client, count=2, order="oldest", media=2)
    assert [r.asset_ids for r in out] == [["i0", "i1"], ["i2", "i3"]]  # 同じ作品を、続けて選ばない


def test_fanvue_drop_bundles_assets_into_one_post(setup):
    config, conn = setup
    _asset(config, conn, "f0", 30, caption="先頭の本文", audience="followers-and-subscribers", price_cents=None)
    _asset(config, conn, "f1", 20, caption="2枚目の本文")
    _asset(config, conn, "f2", 10, caption="3枚目の本文")
    client = _mock_fanvue_client()
    client.upload_media.side_effect = ["m0", "m1", "m2"]
    out = jobs.run_fanvue_drop_batch(config, conn, client, "me", "https://f/{handle}", count=1, order="oldest", media=3)
    assert out[0].executed and out[0].asset_ids == ["f0", "f1", "f2"]
    assert client.create_post.call_count == 1
    kwargs = client.create_post.call_args.kwargs
    assert kwargs["media_uuids"] == ["m0", "m1", "m2"] and kwargs["text"] == "先頭の本文"
    assert kwargs["audience"] == "followers-and-subscribers"  # 先頭の作品の公開範囲
    posts = db.get_posts(conn, ["f0", "f1", "f2"])
    assert all(posts[a]["fanvue"]["status"] == "posted" for a in posts)


def test_schedule_entry_media_is_clamped(setup):
    _, conn = setup
    settings.set_post_schedule(conn, True, [
        {"id": "a", "days": [1], "time": "09:00", "channel": "x", "media": "4"},
        {"id": "b", "days": [1], "time": "09:00", "channel": "x", "media": "99"},
        {"id": "c", "days": [1], "time": "09:00", "channel": "x"},
    ])
    assert [e["media"] for e in settings.get_post_schedule(conn)["entries"]] == [4, 10, 1]
