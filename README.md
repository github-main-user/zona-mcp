# zona-mcp

Search [Zona](https://zona.pub/) for movies, series, and games from an MCP client. Filter releases by audio, subtitles, size, seeds, and peers.

## OpenCode

With [uv](https://docs.astral.sh/uv/) and Git installed:

```sh
opencode mcp add zona --global -- uvx --python 3.14 --from git+https://github.com/github-main-user/zona-mcp.git zona-mcp
```

For other stdio clients, use the command starting at `uvx`.

> Find anime rated above 8.5 with Japanese audio and Russian subtitles. Sort by peers.
