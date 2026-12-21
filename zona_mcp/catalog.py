import re
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, validate_call

from zona_mcp.common import CatalogID, Category, Offset, Page, select


class CatalogFilters(BaseModel):
    """All supplied filters must match within the requested category."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    title: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="Words in a title, including localized titles.",
    )
    rating_above: float | None = Field(
        None, ge=0, le=10, description="Exclusive lower bound on Zona's 0-10 rating."
    )
    anime: bool | None = Field(
        None,
        description="Movies/series only: true requires the anime genre, false excludes it.",
    )
    year: int | None = Field(None, ge=1800, le=2200, description="Exact release year.")
    genre_id: int | None = Field(
        None,
        ge=1,
        le=2_147_483_647,
        description="Zona genre ID in this category's collection.",
    )


class CatalogItem(BaseModel):
    """A Zona catalog entry; use (category, id) for detail lookups."""

    id: str
    title: str
    category: Category
    year: int | None
    rating: float | None = Field(
        description="Zona rating on a 0-10 scale; null when unknown."
    )
    anime: bool | None = Field(description="Has Zona's anime genre; null for games.")


class ItemDetails(CatalogItem):
    original_title: str | None
    russian_title: str | None
    english_title: str | None
    description: str | None = Field(
        description="English synopsis if available, otherwise Russian."
    )
    genre_ids: list[int]
    genres: list[str] = Field(
        description="Zona genre names when supplied by the collection."
    )
    countries: list[str]
    runtime_minutes: int | None
    episode_count: int | None = Field(
        description="Number of listed episodes, when supplied for a series."
    )
    platforms: list[str]
    developer: str | None
    publisher: str | None


# In movie documents genreId is space-delimited; 1750 corresponds to «аниме».
_ANIME = "1750"
_MOVIE_FIELDS = "id,name_original,name_eng,name_rus,year,rating,genreId"
_GAME_FIELDS = "id,name,name_rus,year,rating"
_MOVIE_DETAILS = "genre_name,country,runtime,episodes,description_eng,description"
_GAME_DETAILS = "genre_id,platform,developer,publisher,overview_eng,overview_rus"


def _collection(category: Category) -> str:
    return "game" if category == Category.GAMES else "movie"


def _category_filters(category: Category) -> list[str]:
    if category == Category.GAMES:
        return []
    return [
        "serial:true" if category == Category.SERIES else "serial:false",
        "advertisement:false",
    ]


def _item(category: Category, row: dict[str, Any]) -> CatalogItem:
    games = category == Category.GAMES
    title = (
        row.get("name") if games else row.get("name_eng") or row.get("name_original")
    )
    rating = row.get("rating")
    return CatalogItem(
        id=str(row["id"]),
        title=title or row.get("name_rus") or "(untitled)",
        category=category,
        year=row.get("year") if (row.get("year") or 0) > 0 else None,
        rating=rating if rating is not None and 0 <= rating <= 10 else None,
        anime=None if games else _ANIME in (row.get("genreId") or "").split(),
    )


@validate_call
def search_catalog(
    category: Category,
    filters: CatalogFilters,
    offset: Offset,
    limit: Annotated[int, Field(ge=1, le=1001)],
    *,
    item_ids: list[CatalogID] | None = None,
) -> Page[CatalogItem]:
    """Search one category, most popular first with a stable ID tie-breaker."""
    if offset + limit > 2_147_483_647:
        raise ValueError("The requested page exceeds Solr's 32-bit result window.")
    games = category == Category.GAMES
    clauses = _category_filters(category)
    if item_ids is not None:
        if not item_ids:
            return Page[CatalogItem].from_rows([], 0, offset, 0)
        clauses.append("{!terms f=id}" + ",".join(item_ids))
    if filters.anime is not None:
        if games:
            raise ValueError("The anime filter applies only to movies and series.")
        clauses.append(f"{'' if filters.anime else '-'}genreId:{_ANIME}")
    if filters.rating_above is not None:
        clauses.append(f"rating:{{{filters.rating_above} TO *]")
    if filters.year is not None:
        clauses.append(f"year:{filters.year}")
    if filters.genre_id is not None:
        clauses.append(f"{'genre_id' if games else 'genreId'}:{filters.genre_id}")

    query = "*:*"
    params = {}
    if title := filters.title:
        words = re.findall(r"\w+(?:[.'’]\w+)*", title)
        if not words:
            return Page[CatalogItem].from_rows([], 0, offset, 0)
        params = {
            "defType": "edismax",
            "qf": "name_search" if games else "name_original name_eng name_rus",
        }
        if games:
            # name_search indexes individual terms, including dotted abbreviations.
            query = " ".join(f'"{word}"' for word in words)
            params["mm"] = "100%"
        else:
            escaped = title.replace("\\", "\\\\").replace('"', '\\"')
            query = f'"{escaped}"'

    rows, total = select(
        _collection(category),
        query=query,
        filters=clauses,
        fields=_GAME_FIELDS if games else _MOVIE_FIELDS,
        sort="popularity desc,id asc",
        offset=offset,
        limit=limit,
        params=params,
    )
    return Page[CatalogItem].from_rows(
        [_item(category, row) for row in rows], total, offset, len(rows)
    )


def _names(value: str | list[str] | None) -> list[str]:
    parts = value.split(",") if isinstance(value, str) else value or []
    return [part.strip() for part in parts if part.strip()]


@validate_call
def get_item(category: Category, item_id: CatalogID) -> ItemDetails:
    """Get one item by numeric Zona ID within its category."""
    games = category == Category.GAMES
    fields = (
        f"{_GAME_FIELDS},{_GAME_DETAILS}"
        if games
        else f"{_MOVIE_FIELDS},{_MOVIE_DETAILS}"
    )
    rows, _ = select(
        _collection(category),
        query=f'id:"{item_id}"',
        filters=_category_filters(category),
        fields=fields,
        limit=1,
    )
    if not rows:
        raise ValueError(f"No {category.value} item with ID {item_id}.")
    row = rows[0]
    episodes = row.get("episodes") if category == Category.SERIES else None
    genre_ids = row.get("genre_id" if games else "genreId") or ""
    return ItemDetails(
        **_item(category, row).model_dump(),
        original_title=row.get("name" if games else "name_original") or None,
        russian_title=row.get("name_rus") or None,
        english_title=row.get("name_eng") or None,
        description=row.get("overview_eng" if games else "description_eng")
        or row.get("overview_rus" if games else "description")
        or None,
        genre_ids=[int(token) for token in genre_ids.split() if token.isdecimal()],
        genres=_names(row.get("genre_name")),
        countries=_names(row.get("country")),
        runtime_minutes=row.get("runtime") if (row.get("runtime") or 0) > 0 else None,
        episode_count=sum(bool(part.strip()) for part in episodes.split(";"))
        if episodes
        else None,
        platforms=_names(row.get("platform")),
        developer=row.get("developer") or None,
        publisher=row.get("publisher") or None,
    )
