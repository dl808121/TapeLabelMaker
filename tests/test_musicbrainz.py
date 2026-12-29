# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import io
import json
import unittest
import urllib.error
from email.message import Message
from unittest import mock

from tapelabel import musicbrainz as mb


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload
    def read(self):
        return self.payload
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


def http_error(code: int):
    return urllib.error.HTTPError("https://musicbrainz.org/test", code, "boom", Message(), None)


class QueryTests(unittest.TestCase):
    def test_lucene_special_characters_are_escaped(self):
        album = 'He said "Hello" (live): AC/DC + more?'
        q = mb.build_search_query(album, "Miles Davis")
        self.assertIn('\\"Hello\\"', q)
        self.assertIn("\\(live\\)", q)
        self.assertIn("AC\\/DC", q)
        self.assertIn("\\+", q)
        self.assertIn("\\?", q)
        self.assertTrue(q.startswith('release:"'))
        self.assertIn(' AND artist:"Miles Davis"', q)

    def test_empty_query(self):
        self.assertEqual(mb.build_search_query("", "   "), "")
        self.assertEqual(mb.search_releases("", ""), [])

    def test_search_returns_structured_results(self):
        fixture = {"releases": [{
            "id": "abc", "title": "Kind of Blue", "date": "1959-08-17",
            "artist-credit": [{"name": "Miles Davis", "joinphrase": ""}],
            "track-count": 5, "country": "US", "status": "Official", "disambiguation": "mono",
        }]}
        with mock.patch.object(mb, "_request_json", return_value=fixture) as m:
            res = mb.search_releases("Kind of Blue", "Miles Davis", limit=25, offset=25)
        self.assertEqual(len(res), 1)
        r = res[0]
        self.assertEqual(r["id"], "abc"); self.assertEqual(r["year"], "1959")
        self.assertEqual(r["artist"], "Miles Davis"); self.assertEqual(r["track_count"], 5)
        self.assertEqual(r["country"], "US")
        url = m.call_args.args[0]
        self.assertIn("limit=25", url); self.assertIn("offset=25", url)
        self.assertIn("release%3A", url)  # quoted query

    def test_get_release_keeps_order_discs_and_durations(self):
        fixture = {"title": "Double Album", "artist-credit": [{"name": "X"}], "media": [
            {"position": 1, "title": "Disc A", "tracks": [
                {"title": "One", "length": 181000, "position": 1},
                {"title": "Two", "length": 200500, "position": 2},
            ]},
            {"position": 2, "title": "Disc B", "tracks": [
                {"title": "Three", "length": 0, "position": 1},
            ]},
        ]}
        with mock.patch.object(mb, "_request_json", return_value=fixture):
            rel = mb.get_release("id")
        self.assertEqual([t["title"] for t in rel["tracks"]], ["One", "Two", "Three"])
        self.assertEqual([t["disc"] for t in rel["tracks"]], [1, 1, 2])
        self.assertEqual(rel["tracks"][0]["length"], 181000)
        self.assertEqual(rel["tracks"][2]["length"], 0)


class SplitAndFormatTests(unittest.TestCase):
    def test_split_tracks_is_user_chosen_and_clamped(self):
        tracks = [{"title": str(i), "length": 1000 * i} for i in range(5)]
        a, b = mb.split_tracks(tracks, 2)
        self.assertEqual([x["title"] for x in a], ["0", "1"])
        self.assertEqual([x["title"] for x in b], ["2", "3", "4"])
        a, b = mb.split_tracks(tracks, 0); self.assertEqual(a, []); self.assertEqual(len(b), 5)
        a, b = mb.split_tracks(tracks, 99); self.assertEqual(len(a), 5); self.assertEqual(b, [])

    def test_format_duration(self):
        self.assertEqual(mb.format_duration(0), "0:00")
        self.assertEqual(mb.format_duration(61000), "1:01")
        self.assertEqual(mb.format_duration(3661000), "1:01:01")


class RetryTests(unittest.TestCase):
    def test_retries_transient_503_then_succeeds(self):
        calls = []
        sleeps = []
        def fake_urlopen(req, timeout=None):
            calls.append(timeout)
            if len(calls) <= 2:
                raise http_error(503)
            return FakeResponse(b'{"ok": true}')
        with mock.patch.object(mb.urllib.request, "urlopen", side_effect=fake_urlopen):
            data = mb._request_json("https://example.test/x", retries=2, sleep_fn=sleeps.append,
                                    deadline_seconds=60)
        self.assertEqual(data, {"ok": True})
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(sleeps), 2)

    def test_does_not_retry_permanent_400(self):
        calls = []
        def fake_urlopen(req, timeout=None):
            calls.append(1); raise http_error(400)
        with mock.patch.object(mb.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(mb.MusicBrainzError) as cm:
                mb._request_json("https://example.test/x", retries=2, sleep_fn=lambda s: None)
        self.assertEqual(len(calls), 1)
        self.assertIn("搜索条件", str(cm.exception))
        self.assertIn("400", cm.exception.detail)

    def test_gives_up_after_retries_with_friendly_message(self):
        calls = []
        def fake_urlopen(req, timeout=None):
            calls.append(1); raise http_error(503)
        with mock.patch.object(mb.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(mb.MusicBrainzError) as cm:
                mb._request_json("https://example.test/x", retries=2, sleep_fn=lambda s: None)
        self.assertEqual(len(calls), 3)
        self.assertIn("暂时不可用", str(cm.exception))

    def test_network_error_is_friendly(self):
        def fake_urlopen(req, timeout=None):
            raise urllib.error.URLError("offline")
        with mock.patch.object(mb.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(mb.MusicBrainzError) as cm:
                mb._request_json("https://example.test/x", retries=0, sleep_fn=lambda s: None)
        self.assertIn("无法连接", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
