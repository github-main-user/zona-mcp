#!/usr/bin/env python3
from src.server import server


if __name__ == "__main__":
    server.run(transport="stdio")
