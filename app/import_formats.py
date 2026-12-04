"""Readers for the export files services hand out as ZIP, XML or JSON rather than one CSV.

Each reader turns an export into rows in the Import Studio's generic layout (category,
title, year, creator, rating out of 10, completed, review, ...), so the same validation,
duplicate detection and additive save apply to every source.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import posixpath
import re
import zipfile
from datetime import datetime
from typing import Any
from xml.etree import ElementTree

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeElementTree


MAX_EXPANDED_BYTES = 40 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
# Letterboxd lists one film in several files (watched, ratings, diary, reviews), so a
# 5,000-film export has well over 5,000 rows. The title cap still applies after merging.
MAX_SOURCE_ROWS = 50_000
MAX_CSV_COLUMNS = 128
MAX_CSV_RECORD_CHARS = 1024 * 1024
# Allow a full 5,000-title export with dozens of metadata fields per title.
MAX_DOCUMENT_PARTS = 500_000
# JSON exports list every play or liked song: a 45,000-song Spotify library or a Trakt
# history of 15,000 plays fits. Parsing a crafted file this size stays under ~150 MB.
MAX_JSON_PARTS = 2_000_000
JSON_PART = re.compile(r'["\[{,:]')
STRUCTURED_EXTENSIONS = (".zip", ".xml", ".gz", ".json", ".opml")
LETTERBOXD_FILES = ("watched.csv", "diary.csv", "ratings.csv", "reviews.csv", "watchlist.csv")
# Archive folders holding entries the member removed, or lists and likes that are not history.
LETTERBOXD_SKIPPED_FOLDERS = {"deleted", "orphaned", "lists", "likes"}
MAL_FINISHED = {"completed", "2"}
ANILIST_FINISHED = {"COMPLETED", "REPEATING"}
# Light novels are books; manga, manhwa, manhua and one-shots go on the manga shelf.
ANILIST_BOOK_FORMATS = {"NOVEL"}

Row = dict[str, str]
# Goodreads writes the series into the title: "The Name of the Wind (The Kingkiller Chronicle, #1)".
# Only a trailing bracket holding "#" and a number counts, so "(500) Days of Summer" is left alone.
SERIES_SUFFIX = re.compile(r"\s+\((?=[^()]*#\s*\d)[^()]*\)\s*$")


def plain_book_title(title: str) -> str:
    """The title without a Goodreads-style series note, or the title as given if that's all it is."""
    plain = SERIES_SUFFIX.sub("", title).strip()
    return plain or title


def is_structured(content: bytes, filename: str) -> bool:
    name = (filename or "").lower()
    if name.endswith(STRUCTURED_EXTENSIONS):
        return True
    head = content[:64].lstrip(b"\xef\xbb\xbf \t\r\n")
    return content[:4] == b"PK\x03\x04" or content[:2] == b"\x1f\x8b" or head.startswith((b"<?xml", b"<myanimelist", b"<opml"))


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _score(value: Any, scale: float = 1.0) -> str:
    """Return a rating out of 10 as text, or blank when the member never rated it."""
    number = _number(value)
    if number is None or number <= 0:
        return ""
    return f"{round(number * scale, 1):g}"


def _row(category: str, title: str, *, year: Any = "", creator: str = "", rating: str = "",
         completed: bool = False, review: str = "", episodes: Any = "", chapters: Any = "", volumes: Any = "",
         progress: Any = "") -> Row:
    row = {
        "category": category, "title": title.strip(), "year": _text(year), "creator": creator,
        "rating": rating, "completed": "yes" if completed else "no", "review": review.strip(),
        "episodes": _text(episodes) if _number(episodes) else "",
    }
    # Where the member is in something unfinished: episodes watched or chapters read.
    if not completed and (_number(progress) or 0) >= 1:
        row["progress"] = str(int(_number(progress)))
    if category == "manga":
        row["chapters"] = _text(chapters) if _number(chapters) else ""
        row["volumes"] = _text(volumes) if _number(volumes) else ""
    return row


def _gunzip(content: bytes) -> bytes:
    with gzip.GzipFile(fileobj=io.BytesIO(content)) as handle:
        data = handle.read(MAX_EXPANDED_BYTES + 1)
    if len(data) > MAX_EXPANDED_BYTES:
        raise ValueError("The compressed file expands beyond what one import can read.")
    return data


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Export files must use UTF-8 text encoding.") from exc


class _JsonBudget:
    """Share one object-allocation budget across all JSON documents in a ZIP."""
    def __init__(self):
        self.remaining = MAX_JSON_PARTS

    def read(self, text: str):
        offset = 0
        while match := JSON_PART.search(text, offset):
            self.remaining -= 1
            if self.remaining < 0:
                raise ValueError("The export contains too many JSON fields or values.")
            offset = match.end()
            if match[0] == '"':
                # Skip quoted punctuation with the JSON decoder's own escape rules.
                _, offset = json.decoder.scanstring(text, offset)
        return json.loads(text)


# ---------------------------------------------------------------------------
# Letterboxd: the account export ZIP, or one of its CSV files on its own.

def _letterboxd_key(row: dict[str, str]) -> tuple[str, str]:
    return re.sub(r"\s+", " ", (row.get("Name") or "").strip().casefold()), (row.get("Year") or "").strip()


class ImportRowLimit(ValueError):
    """An export contains too many records to process safely."""


def csv_records(text: str, dialect=csv.excel):
    """Bound each logical record before DictReader can allocate or pad its fields."""
    stream = io.StringIO(text)
    remaining = MAX_CSV_RECORD_CHARS

    def lines():
        nonlocal remaining
        while line := stream.readline(remaining + 1):
            remaining -= len(line)
            if remaining < 0:
                raise ValueError("A CSV record is too long.")
            yield line

    reader = csv.DictReader(lines(), dialect=dialect)
    headers = reader.fieldnames or []
    if len(headers) > MAX_CSV_COLUMNS:
        raise ValueError(f"CSV files are limited to {MAX_CSV_COLUMNS} columns.")

    def records():
        nonlocal remaining
        while True:
            remaining = MAX_CSV_RECORD_CHARS
            row = next(reader, None)
            if row is None:
                return
            if len(headers) + len(row.get(None, ())) > MAX_CSV_COLUMNS:
                raise ValueError(f"CSV files are limited to {MAX_CSV_COLUMNS} columns.")
            yield row

    return headers, records()


def _letterboxd_records(text: str, remaining: int):
    _, records = csv_records(text)
    for number, row in enumerate(records, start=1):
        if number > remaining:
            raise ImportRowLimit(f"Imports are limited to {MAX_SOURCE_ROWS:,} source rows at a time.")
        yield row


def _letterboxd_rows(files: dict[str, str]) -> list[Row]:
    films: dict[tuple[str, str], dict[str, Any]] = {}
    remaining = MAX_SOURCE_ROWS

    def film(row: dict[str, str]) -> dict[str, Any] | None:
        key = _letterboxd_key(row)
        if not key[0]:
            return None
        return films.setdefault(key, {"title": row["Name"].strip(), "year": key[1], "watched": False,
                                      "rating": "", "review": ""})

    def rows(name: str) -> list[dict[str, str]]:
        nonlocal remaining
        text = files.get(name)
        if not text:
            return []
        # Oldest first, so later diary entries and reviews win.
        records = list(_letterboxd_records(text, remaining))
        remaining -= len(records)
        records.sort(key=lambda r: (r.get("Watched Date") or r.get("Date") or ""))
        return records

    for name in ("watched.csv", "diary.csv", "reviews.csv", "ratings.csv"):
        for row in rows(name):
            entry = film(row)
            if entry is None:
                continue
            entry["watched"] = True
            if row.get("Rating"):
                # ratings.csv is read last, so the member's current rating wins over diary ones.
                entry["rating"] = _score(row["Rating"], 2)
            if name == "reviews.csv" and (row.get("Review") or "").strip():
                entry["review"] = row["Review"]
    for row in rows("watchlist.csv"):
        # Watchlist titles arrive unwatched unless another file shows them as seen.
        film(row)
    return [
        _row("movies", item["title"], year=item["year"], rating=item["rating"],
             completed=item["watched"], review=item["review"])
        for item in films.values()
    ]


def letterboxd_csv_name(filename: str) -> str | None:
    """Name the Letterboxd export file a lone CSV came from, when its name says so."""
    base = posixpath.basename((filename or "").replace("\\", "/")).lower()
    for name in LETTERBOXD_FILES:
        stem = name[:-4]
        if base == name or re.fullmatch(rf"{stem}(\s*\(\d+\))?\.csv", base):
            return name
    return None


def _letterboxd_diary_rows(text: str) -> list[dict[str, Any]]:
    """Dated diary visits from diary.csv: {"title", "year", "date", "rewatch", "rating"}."""
    visits = []
    for row in _letterboxd_records(text, MAX_SOURCE_ROWS):
        title = (row.get("Name") or "").strip()
        try:
            watched = datetime.strptime((row.get("Watched Date") or "").strip(), "%Y-%m-%d").date()
        except ValueError:
            continue
        if not title:
            continue
        year = _number(row.get("Year"))
        rating = _score(row.get("Rating"), 2)
        visits.append({
            "title": title, "year": int(year) if year else None, "date": watched,
            "rewatch": (row.get("Rewatch") or "").strip().lower() == "yes",
            "rating": float(rating) if rating else None,
        })
    visits.sort(key=lambda visit: visit["date"])
    return visits


def letterboxd_diary(content: bytes, filename: str) -> list[dict[str, Any]]:
    """The dated visits in a Letterboxd export ZIP or its diary.csv, or [] for anything else."""
    try:
        if content[:4] == b"PK\x03\x04":
            # Match the last eligible diary selected by _letterboxd_from_zip.
            for name, data in reversed(_zip_files(content).items()):
                parts = [part.lower() for part in name.split("/")]
                if parts[-1] == "diary.csv" and not LETTERBOXD_SKIPPED_FOLDERS & set(parts[:-1]):
                    return _letterboxd_diary_rows(_decode(data))
            return []
        if letterboxd_csv_name(filename) == "diary.csv":
            return _letterboxd_diary_rows(_decode(content))
    except ImportRowLimit:
        raise
    except (ValueError, csv.Error):
        return []
    return []


# ---------------------------------------------------------------------------
# Trakt: the JSON files from its data export, alone or zipped.

def _trakt_media(item: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    if isinstance(item.get("movie"), dict):
        return "movies", item["movie"]
    if isinstance(item.get("show"), dict):
        return "tv-shows", item["show"]
    return None


def _trakt_show_finished(item: dict[str, Any], show: dict[str, Any]) -> bool:
    aired = _number(show.get("aired_episodes"))
    if not aired:
        return False
    seen = sum(len(season.get("episodes") or []) for season in item.get("seasons") or [] if isinstance(season, dict))
    return seen >= aired


def _trakt_rows(documents: list[tuple[str, Any]]) -> list[Row]:
    titles: dict[tuple[str, str, str], dict[str, Any]] = {}
    for filename, document in documents:
        if not isinstance(document, list):
            continue
        base = posixpath.basename(filename).lower()
        for item in document:
            if not isinstance(item, dict):
                continue
            found = _trakt_media(item)
            if found is None:
                continue
            category, media = found
            title = _text(media.get("title"))
            if not title:
                continue
            kind = _text(item.get("type")).lower()
            whole_title = kind in {"", "movie", "show"}
            rated = "rated_at" in item and whole_title
            watched = any(key in item for key in ("last_watched_at", "plays", "watched_at"))
            listed = "listed_at" in item and "watchlist" in base
            if not (rated or watched or listed):
                # Collections are owned copies and custom lists are not history.
                continue
            year = _text(media.get("year"))
            entry = titles.setdefault((category, title.casefold(), year), {
                "category": category, "title": title, "year": year, "rating": "", "completed": False,
            })
            if rated:
                entry["rating"] = _score(item.get("rating")) or entry["rating"]
                entry["completed"] = True
            if watched and whole_title:
                entry["completed"] = entry["completed"] or category == "movies" or _trakt_show_finished(item, media)
    return [
        _row(item["category"], item["title"], year=item["year"], rating=item["rating"], completed=item["completed"])
        for item in titles.values()
    ]


def _looks_like_trakt(document: Any) -> bool:
    return isinstance(document, list) and any(
        isinstance(item, dict) and _trakt_media(item) is not None for item in document[:50]
    )


# ---------------------------------------------------------------------------
# AniList: the anime and manga lists the Import Studio fetches from AniList's public API.

def _anilist_title(media: dict[str, Any]) -> str:
    title = media.get("title") or {}
    if not isinstance(title, dict):
        return ""
    return _text(title.get("english") or title.get("romaji") or title.get("userPreferred") or title.get("native"))


def _anilist_rows(document: dict[str, Any]) -> list[Row]:
    rows: list[Row] = []
    seen: set[int] = set()
    for key in ("anime", "manga"):
        collection = document.get(key) or {}
        for media_list in collection.get("lists") or [] if isinstance(collection, dict) else []:
            for entry in (media_list or {}).get("entries") or []:
                media = (entry or {}).get("media") or {}
                media_id = media.get("id")
                title = _anilist_title(media)
                if not title or (media_id is not None and media_id in seen):
                    continue
                if media_id is not None:
                    seen.add(media_id)
                finished = _text(entry.get("status")).upper() in ANILIST_FINISHED
                year = ((media.get("startDate") or {}).get("year")) or media.get("seasonYear") or ""
                review = _text(entry.get("notes"))
                rating = _score(entry.get("score"))
                progress = entry.get("progress")
                if _text(media.get("format")).upper() in ANILIST_BOOK_FORMATS:
                    rows.append(_row("books", title, year=year, rating=rating, completed=finished, review=review,
                                     progress=progress))
                elif key == "manga":
                    rows.append(_row("manga", title, year=year, rating=rating, completed=finished, review=review,
                                     chapters=media.get("chapters"), volumes=media.get("volumes"), progress=progress))
                else:
                    rows.append(_row("anime", title, year=year, rating=rating, completed=finished,
                                     review=review, episodes=media.get("episodes"), progress=progress))
    return rows


# ---------------------------------------------------------------------------
# Steam: the document the browser builds from /import-studio/steam/library/.

STEAM_DEFAULT_PLAYED_MINUTES = 60
STEAM_MAX_MINUTES = 60 * 24 * 365 * 5


def _steam_threshold(value: Any) -> int | None:
    """Minutes of play that count as played. None marks nothing as played."""
    if value is None:
        return None
    if type(value) is int and 1 <= value <= 6000:
        return value
    return STEAM_DEFAULT_PLAYED_MINUTES


def _steam_rows(document: dict[str, Any]) -> list[Row]:
    threshold = _steam_threshold(document.get("played_after_minutes", STEAM_DEFAULT_PLAYED_MINUTES))
    rows: list[Row] = []
    seen: set[int] = set()
    games = document.get("games")
    for game in games if isinstance(games, list) else []:
        if not isinstance(game, dict):
            continue
        appid, title = game.get("appid"), _text(game.get("name"))
        if type(appid) is not int or appid <= 0 or not title or appid in seen:
            continue
        seen.add(appid)
        minutes = game.get("minutes")
        minutes = min(minutes, STEAM_MAX_MINUTES) if type(minutes) is int and minutes > 0 else 0
        row = _row("video-games", title, completed=threshold is not None and minutes >= threshold)
        row["steam_appid"] = str(appid)
        row["steam_minutes"] = str(minutes)
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Spotify: YourLibrary.json from the "Account data" download, alone or in its ZIP.

# Saving this many songs from one album says you know the album, not just a single.
SPOTIFY_LIKED_SONGS_PER_ALBUM = 3


def _spotify_items(document: dict[str, Any], key: str) -> list[dict[str, Any]]:
    items = document.get(key)
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _looks_like_spotify(document: Any) -> bool:
    if not isinstance(document, dict):
        return False
    albums = _spotify_items(document, "albums")[:20]
    tracks = _spotify_items(document, "tracks")[:20]
    shows = _spotify_items(document, "shows")[:20]
    return (any("album" in item and "artist" in item for item in albums + tracks)
            or any("name" in item and "publisher" in item for item in shows))


def _spotify_rows(document: dict[str, Any]) -> list[Row]:
    albums: dict[tuple[str, str], tuple[str, str]] = {}
    for item in _spotify_items(document, "albums"):
        title, artist = _text(item.get("album")), _text(item.get("artist"))
        if title:
            albums.setdefault((title.casefold(), artist.casefold()), (title, artist))
    liked: dict[tuple[str, str], set[str]] = {}
    names: dict[tuple[str, str], tuple[str, str]] = {}
    for item in _spotify_items(document, "tracks"):
        title, artist, track = _text(item.get("album")), _text(item.get("artist")), _text(item.get("track"))
        if not title:
            continue
        key = (title.casefold(), artist.casefold())
        liked.setdefault(key, set()).add(track.casefold() or _text(item.get("uri")))
        names.setdefault(key, (title, artist))
    for key, songs in liked.items():
        if len(songs) >= SPOTIFY_LIKED_SONGS_PER_ALBUM:
            albums.setdefault(key, names[key])
    # Saved albums and albums you kept liking songs from have been listened to.
    rows = [_row("music", title, creator=artist, completed=True) for title, artist in albums.values()]
    shows: set[str] = set()
    for item in _spotify_items(document, "shows"):
        name = _text(item.get("name"))
        if name and name.casefold() not in shows:
            shows.add(name.casefold())
            # A followed show is ongoing, so it arrives as one you're still listening to.
            rows.append(_row("podcasts", name, creator=_text(item.get("publisher"))))
    return rows


def _spotify_from_zip(files: dict[str, bytes], budget: _JsonBudget) -> list[Row] | None:
    for name, data in files.items():
        if posixpath.basename(name).lower() == "yourlibrary.json":
            try:
                document = budget.read(_decode(data))
            except json.JSONDecodeError as exc:
                raise ValueError("YourLibrary.json in this ZIP could not be read.") from exc
            if isinstance(document, dict):
                return _spotify_rows(document)
    return None


# ---------------------------------------------------------------------------
# XML: MyAnimeList-format lists, and OPML subscription files from podcast apps.

def _xml_root(text: str) -> ElementTree.Element:
    # Anywhere in the file: comments or whitespace can push a declaration far past the start.
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise ValueError("XML files with document type declarations aren't accepted.")
    try:
        # The parser retains the tree. Count elements and attributes as it builds
        # it so short, repeated elements cannot expand into unbounded objects.
        remaining = MAX_DOCUMENT_PARTS
        parser = SafeElementTree.iterparse(io.StringIO(text), events=("start",))
        for _, node in parser:
            remaining -= 1 + len(node.attrib)
            if remaining < 0:
                raise ValueError("The export contains too many XML elements or attributes.")
        return parser.root
    except DefusedXmlException as exc:
        raise ValueError("XML files with document type declarations aren't accepted.") from exc
    except ElementTree.ParseError as exc:
        raise ValueError("The XML file could not be read.") from exc


def _opml_rows(root: ElementTree.Element) -> list[Row]:
    """Every feed in a podcast app's subscription export. Episode outlines are skipped."""
    rows: list[Row] = []
    seen: set[str] = set()
    for node in root.iter("outline"):
        if not _text(node.get("xmlUrl")) or _text(node.get("type")).lower() in {"podcast-episode", "episode"}:
            continue
        title = _text(node.get("title") or node.get("text"))
        if not title or title.casefold() in seen:
            continue
        seen.add(title.casefold())
        rows.append(_row("podcasts", title, creator=_text(node.get("author") or node.get("itunes:author"))))
    return rows


def _mal_rows(root: ElementTree.Element) -> list[Row]:
    if root.tag != "myanimelist":
        raise ValueError("This XML file isn't a MyAnimeList-format list or an OPML podcast export.")

    def value(node: ElementTree.Element, name: str) -> str:
        return _text(node.findtext(name))

    rows: list[Row] = []
    for node in root:
        status = value(node, "my_status").lower()
        rating = _score(value(node, "my_score"))
        review = value(node, "my_comments")
        if node.tag == "anime":
            title = value(node, "series_title")
            if title:
                rows.append(_row("anime", title, rating=rating, completed=status in MAL_FINISHED,
                                 review=review, episodes=value(node, "series_episodes"),
                                 progress=value(node, "my_watched_episodes")))
        elif node.tag == "manga":
            title = value(node, "manga_title")
            if title:
                rows.append(_row("manga", title, rating=rating, completed=status in MAL_FINISHED, review=review,
                                 chapters=value(node, "manga_chapters"), volumes=value(node, "manga_volumes"),
                                 progress=value(node, "my_read_chapters")))
    return rows


# ---------------------------------------------------------------------------

def _zip_files(content: bytes) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ValueError("The ZIP file could not be opened.") from exc
    files: dict[str, bytes] = {}
    total = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if not name.lower().endswith((".csv", ".json")):
                continue
            total += info.file_size
            if total > MAX_EXPANDED_BYTES:
                raise ValueError("The ZIP file expands beyond what one import can read.")
            with archive.open(info) as handle:
                data = handle.read(info.file_size + 1)
            if len(data) > info.file_size:
                raise ValueError("The ZIP file could not be read safely.")
            files[name] = data
    return files


def _letterboxd_from_zip(files: dict[str, bytes]) -> list[Row] | None:
    found: dict[str, str] = {}
    for name, data in files.items():
        parts = [part.lower() for part in name.split("/")]
        if LETTERBOXD_SKIPPED_FOLDERS & set(parts[:-1]) or parts[-1] not in LETTERBOXD_FILES:
            continue
        found[parts[-1]] = _decode(data)
    if not found:
        return None
    return _letterboxd_rows(found)


def read_structured(content: bytes, filename: str) -> tuple[str, list[Row]]:
    """Return (source, generic rows) for a ZIP, XML, gzip or JSON export."""
    name = (filename or "").lower()
    budget = _JsonBudget()
    if content[:2] == b"\x1f\x8b":
        content = _gunzip(content)
        name = name.removesuffix(".gz")
    if content[:4] == b"PK\x03\x04":
        files = _zip_files(content)
        rows = _letterboxd_from_zip(files)
        if rows is not None:
            return "letterboxd", rows
        rows = _spotify_from_zip(files, budget)
        if rows is not None:
            return "spotify", rows
        documents = []
        for member, data in files.items():
            if member.lower().endswith(".json"):
                try:
                    documents.append((member, budget.read(_decode(data))))
                except json.JSONDecodeError:
                    continue
        if any(_looks_like_trakt(document) for _, document in documents):
            return "trakt", _trakt_rows(documents)
        raise ValueError("This ZIP doesn't contain a Letterboxd, Trakt or Spotify export. Extract it and choose the CSV inside instead.")
    text = _decode(content).lstrip()
    if text.startswith("<"):
        root = _xml_root(text)
        if root.tag == "opml":
            return "opml", _opml_rows(root)
        return "myanimelist", _mal_rows(root)
    if text.startswith(("{", "[")):
        try:
            document = budget.read(text)
        except json.JSONDecodeError as exc:
            raise ValueError("The JSON file could not be read.") from exc
        if isinstance(document, dict) and document.get("source") == "anilist":
            return "anilist", _anilist_rows(document)
        if isinstance(document, dict) and document.get("source") == "steam":
            return "steam", _steam_rows(document)
        if _looks_like_spotify(document):
            return "spotify", _spotify_rows(document)
        if _looks_like_trakt(document):
            return "trakt", _trakt_rows([(name, document)])
        raise ValueError("This JSON file isn't a Trakt, Spotify, AniList or Steam export. To restore an OmniTrackr backup, use Import Data in your library instead.")
    raise ValueError("This file isn't a format the Import Studio reads. Choose a CSV, TSV, ZIP, XML, OPML or JSON export.")
