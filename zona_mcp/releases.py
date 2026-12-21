import re
from datetime import datetime
from typing import Literal, Self
from urllib.parse import parse_qs, unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from zona_mcp.common import Category, Page, select


class ReleaseFilters(BaseModel):
    """Constraints apply to each release before sorting and pagination."""

    model_config = ConfigDict(extra="forbid")

    audio_language: str | None = Field(
        default=None,
        description="Required movie/series audio track code, e.g. ja, ru, en.",
    )
    subtitle_language: str | None = Field(
        default=None, description="Required movie/series subtitle track code, e.g. ru."
    )
    game_language: str | None = Field(
        default=None,
        description="Required game localization code; does not imply voice support.",
    )
    min_size_bytes: int | None = Field(
        default=None,
        ge=0,
        description="Inclusive minimum download size in bytes; excludes unknown sizes.",
    )
    max_size_bytes: int | None = Field(
        default=None,
        ge=0,
        le=2**63 - 1,
        description="Inclusive bytes; unknown sizes excluded. For strictly under 50 GB use 49999999999.",
    )
    min_seeds: int | None = Field(
        default=None, ge=0, description="Minimum reported seed count, inclusive."
    )
    min_peers: int | None = Field(
        default=None, ge=0, description="Minimum reported peer count, inclusive."
    )
    sort_by: Literal["seeds", "peers", "size_bytes", "updated"] = Field(
        default="seeds",
        description="Sort all matching releases across the supplied parent IDs by this field.",
    )
    sort_direction: Literal["asc", "desc"] = Field(
        default="desc",
        description="Ascending (smallest/oldest first) or descending (largest/newest first).",
    )

    @field_validator("audio_language", "subtitle_language", "game_language")
    @classmethod
    def normalize_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.strip().lower()
        code = {"jp": "ja", "jpn": "ja", "rus": "ru", "eng": "en"}.get(code, code)
        if not re.fullmatch("[a-z]{2}", code):
            raise ValueError("Use a two-letter language code such as ja, ru or en.")
        return code

    @model_validator(mode="after")
    def validate_size_range(self) -> Self:
        if (
            self.max_size_bytes is not None
            and (self.min_size_bytes or 0) > self.max_size_bytes
        ):
            raise ValueError("min_size_bytes must not exceed max_size_bytes.")
        return self


class Release(BaseModel):
    release_id: str
    item_id: str
    title: str
    size_bytes: int | None
    seeds: int | None
    peers: int | None
    audio_languages: list[str]
    subtitle_languages: list[str]
    game_languages: list[str]
    resolution: str | None
    platform: str | None
    updated: datetime | None
    link: str | None


_AUDIO = ("languages_mod", "languages", "languages_parser")
_SUBTITLES = ("subtitles_mod", "subtitles", "subtitles_parser")
_GAME_LANGUAGES = ("languages_mod", "languages_parser")


def _codes(row: dict, fields: tuple[str, ...]) -> list[str]:
    # Prefer moderator metadata, then release metadata, then parser guesses.
    for field in fields:
        tokens = (row.get(field) or "").split(" ")
        codes = list(
            dict.fromkeys(token for token in tokens if re.fullmatch("[a-z]{2}", token))
        )
        if codes or "none" in tokens:
            return codes
    return []


def _language_filter(fields: tuple[str, ...], code: str) -> str:
    # These are untokenized Solr strings. Mirror _codes' field priority, including
    # explicit "none", so weaker metadata cannot override an authoritative value.
    clauses = []
    missing = []
    for field in fields:
        match = f"{field}:/(.* )?{code}( .*)?/"
        clauses.append("(" + " AND ".join([*missing, match]) + ")")
        missing.append(f"(*:* AND -{field}:/(.* )?([a-z]{{2}}|none)( .*)?/)")
    return "(" + " OR ".join(clauses) + ")"


def _release(row: dict, games: bool, parent_field: str) -> Release:
    link = row.get("torrent_download_link") or None
    if not link and row.get("hash"):
        link = f"magnet:?xt=urn:btih:{row['hash']}"
    title = row.get("title")
    if not title and link:
        url = urlsplit(link)
        title = next(iter(parse_qs(url.query).get("dn", [])), None)
        if not title and url.scheme in {"http", "https"}:
            title = unquote(url.path.rsplit("/", 1)[-1])
    return Release(
        release_id=str(row["id"]),
        item_id=str(row[parent_field]),
        title=title or f"Release {row['id']}",
        size_bytes=row["size_bytes"] if (row.get("size_bytes") or 0) > 0 else None,
        seeds=row.get("seeds"),
        peers=row.get("peers"),
        audio_languages=[] if games else _codes(row, _AUDIO),
        subtitle_languages=[] if games else _codes(row, _SUBTITLES),
        game_languages=_codes(row, _GAME_LANGUAGES) if games else [],
        resolution=row.get("resolution") or None,
        platform=row.get("platform") or None,
        updated=row.get("last_update") or None,
        link=link,
    )


def search_releases(
    category: Category,
    item_ids: list[str] | None,
    filters: ReleaseFilters,
    offset: int,
    limit: int,
) -> Page[Release]:
    """Search one release collection for all parent IDs, with a stable global sort."""
    if offset < 0 or limit < 1:
        raise ValueError("offset must be nonnegative and limit must be positive.")
    if any(not re.fullmatch("[0-9]+", item_id) for item_id in item_ids or []):
        raise ValueError("item_ids must be numeric catalog IDs.")
    games = category == Category.GAMES
    if games and (filters.audio_language or filters.subtitle_language):
        raise ValueError(
            "Games only report game_language, not audio or subtitle tracks."
        )
    if not games and filters.game_language:
        raise ValueError("game_language is only available for games.")
    if item_ids == [] or filters.max_size_bytes == 0:
        return Page[Release].from_rows([], 0, offset, 0)

    parent = "game_id" if games else "kinopoisk_id"
    clauses = [
        f"{parent}:[1 TO *]",
        '(torrent_download_link:{"" TO *] OR hash:{"" TO *])',
    ]
    if item_ids is not None:
        clauses.append(f"{{!terms f={parent}}}" + ",".join(dict.fromkeys(item_ids)))
    if not games:
        clauses.extend(["-trailer:true", "-advertisement:true"])
    for fields, code in (
        (_AUDIO, filters.audio_language),
        (_SUBTITLES, filters.subtitle_language),
        (_GAME_LANGUAGES, filters.game_language),
    ):
        if code is not None:
            clauses.append(_language_filter(fields, code))
    if filters.min_size_bytes is not None or filters.max_size_bytes is not None:
        low = max(1, filters.min_size_bytes or 0)
        high = filters.max_size_bytes if filters.max_size_bytes is not None else "*"
        clauses.append(f"size_bytes:[{low} TO {high}]")
    for field, minimum in (("seeds", filters.min_seeds), ("peers", filters.min_peers)):
        if minimum is not None:
            clauses.append(f"{field}:[{minimum} TO *]")

    fields = (
        ("platform", *_GAME_LANGUAGES)
        if games
        else ("resolution", *_AUDIO, *_SUBTITLES)
    )
    sort_field = "last_update" if filters.sort_by == "updated" else filters.sort_by
    rows, total = select(
        "game_torrent" if games else "torrent",
        filters=clauses,
        fields=",".join(
            (
                "id",
                parent,
                "title",
                "size_bytes",
                "seeds",
                "peers",
                "last_update",
                "torrent_download_link",
                "hash",
                *fields,
            )
        ),
        sort=f"{sort_field} {filters.sort_direction},id asc",
        offset=offset,
        limit=limit,
    )
    return Page[Release].from_rows(
        [_release(row, games, parent) for row in rows], total, offset, len(rows)
    )
