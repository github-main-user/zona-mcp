import json

from pydantic import BaseModel

from zona_mcp.common import Category, Page, select


class ReleaseFile(BaseModel):
    name: str
    size_bytes: int | None = None


class ReleaseDetails(BaseModel):
    release_id: str
    item_id: str
    notes: str | None
    dubbing: str | None
    episodes: str | None
    last_updated: str | None
    files: Page[ReleaseFile]


def _file_list(row: dict) -> list[ReleaseFile]:
    for field in ("files", "filenames"):
        value = row.get(field)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if isinstance(value, dict) and value:
            return [
                ReleaseFile(
                    name=name, size_bytes=size if isinstance(size, int) else None
                )
                for name, size in value.items()
            ]
        if isinstance(value, list) and value:
            return [ReleaseFile(name=name) for name in value if isinstance(name, str)]
    return []


def get_release(
    category: Category, release_id: str, offset: int, limit: int
) -> ReleaseDetails:
    games = category == Category.GAMES
    parent_field = "game_id" if games else "kinopoisk_id"
    rows, _ = select(
        "game_torrent" if games else "torrent",
        query=f"id:{release_id}",
        limit=1,
        fields=f"id,{parent_field},last_update,files,filenames,description,translate_info,episodes",
    )
    if not rows:
        raise ValueError(
            f"No release with ID {release_id} in the {category.value} release index."
        )
    row = rows[0]
    files = _file_list(row)
    window = files[offset : offset + limit]
    return ReleaseDetails(
        release_id=release_id,
        item_id=str(row[parent_field]),
        notes=row.get("description") or None,
        dubbing=row.get("translate_info") or None,
        episodes=row.get("episodes") or None,
        last_updated=row.get("last_update"),
        files=Page[ReleaseFile].from_rows(window, len(files), offset, len(window)),
    )
