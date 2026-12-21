from pydantic import BaseModel, Field

from zona_mcp.catalog import CatalogFilters, CatalogItem, search_catalog
from zona_mcp.common import Category
from zona_mcp.releases import Release, ReleaseFilters, search_releases

DIRECT_JOIN_LIMIT = 1000
SCAN_BATCH = 100
SCAN_BATCHES_PER_CALL = 3


class ReleaseMatch(BaseModel):
    item: CatalogItem
    release: Release


class MatchPage(BaseModel):
    items: list[ReleaseMatch]
    total: int | None = Field(
        description="Exact match count, or null when scanning a broad search."
    )
    next_offset: int | None = Field(
        description="Continue with this offset and the same filters; null means exhausted."
    )


def _scan_ranked_releases(
    categories: tuple[Category, ...],
    catalog: CatalogFilters,
    releases: ReleaseFilters,
    offset: int,
    limit: int,
) -> MatchPage:
    """For broad catalogs, join batches in release order without materializing every title."""
    matches = []
    for _ in range(SCAN_BATCHES_PER_CALL):
        batch = search_releases(categories[0], None, releases, offset, SCAN_BATCH)
        ids = list(dict.fromkeys(r.item_id for r in batch.items))
        parents = {}
        for kind in categories:
            page = search_catalog(kind, catalog, 0, SCAN_BATCH, item_ids=ids)
            parents.update((item.id, item) for item in page.items)
        for release in batch.items:
            offset += 1
            if item := parents.get(release.item_id):
                matches.append(ReleaseMatch(item=item, release=release))
                if len(matches) == limit:
                    return MatchPage(
                        items=matches,
                        total=None,
                        next_offset=offset if offset < batch.total else None,
                    )
        if batch.next_offset is None:
            return MatchPage(items=matches, total=None, next_offset=None)
    return MatchPage(items=matches, total=None, next_offset=offset)


def find_matches(
    category: Category | None,
    catalog: CatalogFilters,
    releases: ReleaseFilters,
    offset: int,
    limit: int,
) -> MatchPage:
    categories = (category,) if category else (Category.MOVIES, Category.SERIES)
    if not catalog.model_dump(exclude_none=True):
        return _scan_ranked_releases(categories, catalog, releases, offset, limit)
    parents: dict[str, CatalogItem] = {}
    for kind in categories:
        page = search_catalog(kind, catalog, 0, DIRECT_JOIN_LIMIT)
        if len(parents) + page.total > DIRECT_JOIN_LIMIT:
            return _scan_ranked_releases(categories, catalog, releases, offset, limit)
        parents.update((item.id, item) for item in page.items)

    if not parents:
        return MatchPage(items=[], total=0, next_offset=None)
    # Movies and series share an ID namespace and release index. Querying the union
    # once applies ranking and pagination to all releases, not just each title.
    page = search_releases(categories[0], list(parents), releases, offset, limit)
    return MatchPage(
        items=[ReleaseMatch(item=parents[r.item_id], release=r) for r in page.items],
        total=page.total,
        next_offset=page.next_offset,
    )
