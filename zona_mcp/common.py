import json
from enum import StrEnum
from http.client import HTTPException
from typing import Annotated, Any, Self
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field


class Category(StrEnum):
    MOVIES = "movies"
    SERIES = "series"
    GAMES = "games"


CatalogID = Annotated[str, Field(pattern=r"^[0-9]{1,20}$")]
Offset = Annotated[int, Field(ge=0)]
Limit = Annotated[int, Field(ge=1, le=50)]


class Page[T](BaseModel):
    items: list[T]
    total: int
    next_offset: int | None

    @classmethod
    def from_rows(cls, items: list[T], total: int, offset: int, consumed: int) -> Self:
        end = offset + consumed
        return cls(
            items=items,
            total=total,
            next_offset=end if consumed and end < total else None,
        )


class CatalogUnavailable(RuntimeError):
    """The upstream service could not answer a read-only query."""


def select(
    collection: str,
    *,
    query: str = "*:*",
    filters: list[str] | None = None,
    fields: str,
    sort: str = "id asc",
    offset: int = 0,
    limit: int = 20,
    params: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    # Form POST also handles multi-title queries too long for a proxy's URL limit.
    body = urlencode(
        {
            **(params or {}),
            "q": query,
            "fq": filters or [],
            "fl": fields,
            "sort": sort,
            "start": offset,
            "rows": limit,
            "wt": "json",
        },
        doseq=True,
    ).encode("ascii")
    request = Request(
        f"https://zsolr3.zonasearch.com/solr/{collection}/select/", data=body
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)["response"]
        return result["docs"], int(result["numFound"])
    except HTTPError as error:
        raise CatalogUnavailable(
            f"Zona {collection} returned HTTP {error.code}."
        ) from error
    except (URLError, OSError, HTTPException) as error:
        raise CatalogUnavailable(
            f"Could not reach Zona {collection}: {error}"
        ) from error
    except (ValueError, KeyError, TypeError) as error:
        raise CatalogUnavailable(
            f"Zona {collection} returned an invalid catalog response."
        ) from error
