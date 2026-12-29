# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""MusicBrainz / Cover Art Archive client.

Thread-safe pure functions: the Tk UI runs these in worker threads and only
passes results back through a queue (never calls Tk from a worker).
"""
from __future__ import annotations

import io
import json
import os
import re
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from . import constants as C

MB_API = "https://musicbrainz.org/ws/2"
CAA_BASE = "https://coverartarchive.org/release"
MB_UA = "TapeLabelMaker/2.0.0 (desktop cassette label maker)"
RETRYABLE_HTTP = {429, 500, 502, 503, 504}
MAX_COVER_BYTES = 40 * 1024 * 1024


class MusicBrainzError(Exception):
    """User-readable error message (Chinese) with optional technical detail."""

    def __init__(self, message: str, *, detail: str | None = None):
        super().__init__(message)
        self.detail = detail


def escape_lucene(value: str) -> str:
    """Escape MusicBrainz's Lucene query-syntax special characters."""
    special = set('+-&|!(){}[]^"~*?:\\/')
    out = []
    for ch in str(value):
        if ch in special:
            out.append("\\")
        out.append(ch)
    return "".join(out)


def build_search_query(album: str, artist: str) -> str:
    parts: list[str] = []
    if (album or "").strip():
        parts.append('release:"' + escape_lucene(album.strip()) + '"')
    if (artist or "").strip():
        parts.append('artist:"' + escape_lucene(artist.strip()) + '"')
    return " AND ".join(parts)


def _artist_credit(rel: dict) -> str:
    ac = rel.get("artist-credit") or []
    try:
        return "".join(str(x.get("name", "")) + (x.get("joinphrase", "") or "") for x in ac).strip()
    except Exception:
        return ""


def _http_error_message(code: int) -> str:
    if code == 429:
        return "MusicBrainz 请求过于频繁，请稍等片刻再试。"
    if code == 404:
        return "MusicBrainz 上没有找到该条目。"
    if code == 400:
        return "搜索条件无法解析，请检查关键词（引号等特殊字符可换一种写法）。"
    if code in RETRYABLE_HTTP:
        return "MusicBrainz 服务暂时不可用，已重试仍未成功，请稍后再试。"
    return f"MusicBrainz 返回错误（HTTP {code}）。"


def _request_json(url: str, *, retries: int = 2, timeout: float = 12.0,
                  deadline_seconds: float = 32.0, sleep_fn=time.sleep) -> dict:
    """GET JSON with bounded retries for transient errors only.

    It deliberately does NOT retry permanent 4xx errors (except 429), and a
    total deadline prevents the old worst-case wait of >1 minute.
    """
    last_detail = ""
    start = time.monotonic()
    deadline = start + float(deadline_seconds)
    for attempt in range(retries + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0.2:
            break
        request = urllib.request.Request(url, headers={"User-Agent": MB_UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=min(timeout, remaining)) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            last_detail = f"HTTP {code}: {exc}"
            if code in RETRYABLE_HTTP and attempt < retries:
                retry_after = None
                try:
                    retry_after = float(exc.headers.get("Retry-After")) if exc.headers else None
                except Exception:
                    retry_after = None
                delay = retry_after if retry_after is not None else min(4.0, 1.2 * (2 ** attempt))
                if time.monotonic() + delay < deadline:
                    sleep_fn(delay)
                    continue
            raise MusicBrainzError(_http_error_message(code), detail=last_detail) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
            last_detail = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                delay = min(4.0, 1.0 * (2 ** attempt))
                if time.monotonic() + delay < deadline:
                    sleep_fn(delay)
                    continue
            raise MusicBrainzError("无法连接 MusicBrainz，请检查网络后重试。", detail=last_detail) from exc
        except (ValueError, UnicodeError) as exc:
            raise MusicBrainzError("MusicBrainz 返回了无法解析的数据。", detail=str(exc)) from exc
    raise MusicBrainzError("连接 MusicBrainz 超时，请稍后重试。", detail=last_detail)


def search_releases(album: str, artist: str, limit: int = 25, offset: int = 0) -> list[dict]:
    query = build_search_query(album, artist)
    if not query:
        return []
    limit = max(1, min(100, int(limit)))
    offset = max(0, int(offset))
    url = (MB_API + "/release/?query=" + urllib.parse.quote(query)
           + f"&fmt=json&limit={limit}&offset={offset}")
    data = _request_json(url)
    results: list[dict] = []
    for rel in data.get("releases", []) or []:
        date = str(rel.get("date") or "")
        year = date[:4]
        title = str(rel.get("title") or "").strip()
        artist_name = _artist_credit(rel) or "(未知艺术家)"
        try:
            track_count = int(rel.get("track-count")) if rel.get("track-count") is not None else None
        except (TypeError, ValueError):
            track_count = None
        results.append({
            "id": str(rel.get("id") or ""),
            "title": title or "(无标题)",
            "artist": artist_name,
            "date": date,
            "year": year,
            "country": str(rel.get("country") or ""),
            "track_count": track_count,
            "status": str(rel.get("status") or ""),
            "disambiguation": str(rel.get("disambiguation") or ""),
        })
    return results


def get_release(mbid: str) -> dict:
    """Fetch a release with its ordered track list (incl. disc + duration)."""
    if not mbid:
        raise MusicBrainzError("缺少专辑 ID。")
    url = MB_API + "/release/" + urllib.parse.quote(str(mbid)) + "?inc=recordings&fmt=json"
    data = _request_json(url)
    tracks: list[dict] = []
    media = data.get("media", []) or []
    for i, medium in enumerate(media, 1):
        disc = int(medium.get("position") or i) if str(medium.get("position") or i).isdigit() else i
        disc_title = str(medium.get("title") or "")
        for pos, track in enumerate(medium.get("tracks", []) or [], 1):
            title = str(track.get("title") or "").strip()
            if not title:
                continue
            try:
                length = int(track.get("length") or 0)
            except (TypeError, ValueError):
                length = 0
            tracks.append({
                "title": title,
                "length": length,
                "disc": disc,
                "disc_title": disc_title,
                "position": int(track.get("position") or pos) if str(track.get("position") or pos).isdigit() else pos,
            })
    return {
        "id": mbid,
        "title": str(data.get("title") or ""),
        "artist": _artist_credit(data) or "(未知艺术家)",
        "tracks": tracks,
    }


def get_tracks(mbid: str) -> list[dict]:
    return get_release(mbid)["tracks"]


def split_tracks(tracks: list[dict], a_count: int) -> tuple[list[dict], list[dict]]:
    """Split ordered tracks at a user-chosen count. Clamps to [0, n]."""
    n = len(tracks or [])
    try:
        k = int(a_count)
    except (TypeError, ValueError):
        k = (n + 1) // 2
    k = max(0, min(n, k))
    return list(tracks[:k]), list(tracks[k:])


def format_duration(ms: int) -> str:
    try:
        seconds = int(round(float(ms) / 1000.0))
    except (TypeError, ValueError):
        return "0:00"
    if seconds < 0:
        seconds = 0
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def download_cover(mbid: str, cache_dir: str | os.PathLike, *, timeout: float = 18.0) -> str | None:
    """Download the front cover into a managed cache and return its path.

    Returns None for a missing/invalid cover; raises MusicBrainzError for
    network/server failures so the caller can mention it without losing tracks.
    """
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(mbid)) or "cover"
    url = CAA_BASE + "/" + urllib.parse.quote(str(mbid)) + "/front"
    request = urllib.request.Request(url, headers={"User-Agent": MB_UA})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            data = r.read(MAX_COVER_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise MusicBrainzError("专辑封面获取失败，歌单仍可导入。", detail=f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
        raise MusicBrainzError("专辑封面获取失败，歌单仍可导入。", detail=str(exc)) from exc
    if not data or len(data) > MAX_COVER_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
            fmt = (im.format or "").upper()
    except Exception:
        return None
    ext = {"JPEG": ".jpg", "JPG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "TIFF": ".tiff"}.get(fmt, ".jpg")
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"cover_{safe}{ext}"
    fd, tmp = tempfile.mkstemp(prefix="cover_", suffix=".tmp", dir=str(folder))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return str(target)


def is_managed_cover(path: str | None) -> bool:
    if not path:
        return False
    try:
        return Path(path).resolve().parent == C.cover_cache_dir().resolve() and Path(path).name.startswith("cover_")
    except Exception:
        return False
