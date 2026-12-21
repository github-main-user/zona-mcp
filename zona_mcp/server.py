import asyncio

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from zona_mcp import catalog, releases
from zona_mcp.common import CatalogID, Category, Limit, Offset, Page
from zona_mcp.discovery import MatchPage, find_matches
from zona_mcp.release_details import ReleaseDetails, get_release

server = FastMCP(
    "zona-mcp",
    instructions=(
        "Use find_releases to combine title, genre or rating criteria with download constraints. "
        "Use search_catalog for title discovery without downloads; pass the returned ID and "
        "category to get_item_details or list_releases. A release_id identifies one download, "
        "not its parent title. Language and swarm counts are Zona's reported metadata, not "
        "verified track contents or live speeds. All tools are read-only."
    ),
)
READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, openWorldHint=True
)


@server.tool(annotations=READ_ONLY)
async def search_catalog(
    category: Category,
    filters: catalog.CatalogFilters | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Page[catalog.CatalogItem]:
    """Browse or search titles in one catalog. Pass next_offset for the next page."""
    return await asyncio.to_thread(
        catalog.search_catalog,
        category,
        filters or catalog.CatalogFilters(),
        offset,
        limit,
    )


@server.tool(annotations=READ_ONLY)
async def get_item_details(
    category: Category, item_id: CatalogID
) -> catalog.ItemDetails:
    """Look up one movie, series or game by its catalog ID, including its description."""
    return await asyncio.to_thread(catalog.get_item, category, item_id)


@server.tool(annotations=READ_ONLY)
async def list_releases(
    category: Category,
    item_id: CatalogID,
    filters: releases.ReleaseFilters | None = None,
    offset: Offset = 0,
    limit: Limit = 10,
) -> Page[releases.Release]:
    """Get matching download links for one title. Filter and sort before pagination."""
    return await asyncio.to_thread(
        releases.search_releases,
        category,
        [item_id],
        filters or releases.ReleaseFilters(),
        offset,
        limit,
    )


@server.tool(annotations=READ_ONLY)
async def find_releases(
    catalog_filters: catalog.CatalogFilters,
    release_filters: releases.ReleaseFilters | None = None,
    category: Category | None = None,
    offset: Offset = 0,
    limit: Limit = 10,
) -> MatchPage:
    """Find releases across matching titles, ranked together. Omit category to include
    both movies and series (e.g. anime); specify games for games. For broad searches
    total may be unknown and a page may be short or empty: follow next_offset until null."""
    return await asyncio.to_thread(
        find_matches,
        category,
        catalog_filters,
        release_filters or releases.ReleaseFilters(),
        offset,
        limit,
    )


@server.tool(annotations=READ_ONLY)
async def get_release_details(
    category: Category,
    release_id: CatalogID,
    file_offset: Offset = 0,
    file_limit: Limit = 20,
) -> ReleaseDetails:
    """Inspect dubbing notes, episode coverage, update date and a page of included files and sizes."""
    return await asyncio.to_thread(
        get_release, category, release_id, file_offset, file_limit
    )


def main() -> None:
    server.run(transport="stdio")
