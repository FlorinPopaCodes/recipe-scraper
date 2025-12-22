#!/usr/bin/env python3
"""
AllRecipes.com Recipe Scraper

Ethical web scraper for collecting recipes from allrecipes.com using the
recipe-scrapers library. Supports resumability, rate limiting, and exports
to JSONL format.

Usage:
    uv run scrape_allrecipes.py [--limit N] [--output FILE] [--state FILE]

Requirements:
    - uv sync (to install dependencies)
    - Python 3.10+
"""

import argparse
import json
import random
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import requests
from recipe_scrapers import scrape_html
from tqdm import tqdm


# Configuration
SITEMAP_INDEX_URL = "https://www.allrecipes.com/sitemap.xml"
USER_AGENT = (
    "AllRecipesScraper/1.0 (Educational/Personal Use; "
    "https://github.com/example/allrecipes-scraper; contact@example.com)"
)
MIN_DELAY_SECONDS = 2.0
MAX_DELAY_SECONDS = 5.0
MAX_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 30

# Recipe URL pattern
RECIPE_URL_PATTERN = re.compile(r"https://www\.allrecipes\.com/recipe/\d+/")

# XML namespace for sitemaps
SITEMAP_NAMESPACE = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

# Sitemap cache directory
SITEMAP_CACHE_DIR = Path("data/sitemaps")


@dataclass
class ScraperState:
    """Persistent state for resumable scraping."""

    scraped_urls: set = field(default_factory=set)
    failed_urls: list = field(default_factory=list)
    last_updated: str = ""
    total_recipes: int = 0
    sitemap_urls_count: int = 0

    def to_dict(self) -> dict:
        return {
            "scraped_urls": list(self.scraped_urls),
            "failed_urls": self.failed_urls,
            "last_updated": self.last_updated,
            "total_recipes": self.total_recipes,
            "sitemap_urls_count": self.sitemap_urls_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScraperState":
        return cls(
            scraped_urls=set(data.get("scraped_urls", [])),
            failed_urls=data.get("failed_urls", []),
            last_updated=data.get("last_updated", ""),
            total_recipes=data.get("total_recipes", 0),
            sitemap_urls_count=data.get("sitemap_urls_count", 0),
        )

    def save(self, path: Path) -> None:
        self.last_updated = datetime.now(timezone.utc).isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: Path) -> "ScraperState":
        if path.exists():
            with open(path) as f:
                return cls.from_dict(json.load(f))
        return cls()


class RateLimitedSession:
    """HTTP session with rate limiting and exponential backoff."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.last_request_time = 0.0

    def _wait_for_rate_limit(self) -> None:
        """Wait for rate limit with random jitter."""
        elapsed = time.time() - self.last_request_time
        delay = random.uniform(MIN_DELAY_SECONDS, MAX_DELAY_SECONDS)
        if elapsed < delay:
            time.sleep(delay - elapsed)
        # Update timestamp after wait to ensure proper delay between requests
        self.last_request_time = time.time()

    def get(self, url: str) -> requests.Response:
        """Make GET request with rate limiting and retries."""
        self._wait_for_rate_limit()

        last_error: requests.RequestException | None = None
        for attempt in range(MAX_RETRIES):
            try:
                response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)

                # Check for rate limiting response
                if response.status_code == 429:
                    try:
                        retry_after = int(response.headers.get("Retry-After", 60))
                    except (ValueError, TypeError):
                        retry_after = 60  # Default if header is not an integer
                    print(f"\nRate limited. Waiting {retry_after}s...")
                    time.sleep(retry_after)
                    continue

                response.raise_for_status()
                return response

            except requests.RequestException as e:
                last_error = e
                if attempt < MAX_RETRIES - 1:
                    backoff = INITIAL_BACKOFF_SECONDS * (2**attempt)
                    print(f"\nRetry {attempt + 1}/{MAX_RETRIES} after {backoff}s: {e}")
                    time.sleep(backoff)

        # If we get here, all retries failed
        if last_error is not None:
            raise last_error
        raise requests.RequestException(f"Failed to fetch {url} after {MAX_RETRIES} retries")


def get_cached_or_fetch(session: RateLimitedSession, url: str, cache_dir: Path) -> bytes:
    """Fetch URL content, using cache if available."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Create safe filename from URL
    filename = url.replace("https://", "").replace("/", "_").replace(".", "_") + ".xml"
    cache_path = cache_dir / filename

    if cache_path.exists():
        print(f"Using cached: {cache_path.name}")
        return cache_path.read_bytes()

    print(f"Fetching: {url}")
    response = session.get(url)
    cache_path.write_bytes(response.content)
    return response.content


def parse_sitemap_index(session: RateLimitedSession, url: str) -> list[str]:
    """Parse sitemap index to get child sitemap URLs."""
    content = get_cached_or_fetch(session, url, SITEMAP_CACHE_DIR)
    root = ET.fromstring(content)

    sitemap_urls = []

    for sitemap in root.findall(".//sm:sitemap/sm:loc", SITEMAP_NAMESPACE):
        if sitemap.text:
            sitemap_urls.append(sitemap.text)

    # If no sitemaps found, this might be a regular sitemap
    if not sitemap_urls:
        for url_elem in root.findall(".//sm:url/sm:loc", SITEMAP_NAMESPACE):
            if url_elem.text:
                sitemap_urls.append(url_elem.text)

    return sitemap_urls


def parse_sitemap(session: RateLimitedSession, url: str) -> Iterator[str]:
    """Parse sitemap to extract recipe URLs."""
    try:
        content = get_cached_or_fetch(session, url, SITEMAP_CACHE_DIR)
        root = ET.fromstring(content)

        for url_elem in root.findall(".//sm:url/sm:loc", SITEMAP_NAMESPACE):
            if url_elem.text and RECIPE_URL_PATTERN.match(url_elem.text):
                yield url_elem.text

    except (requests.RequestException, ET.ParseError) as e:
        print(f"Error parsing sitemap {url}: {e}")


def discover_recipe_urls(session: RateLimitedSession) -> list[str]:
    """Discover all recipe URLs from sitemaps."""
    recipe_urls = []

    # First, get sitemap index
    sitemap_urls = parse_sitemap_index(session, SITEMAP_INDEX_URL)

    if not sitemap_urls:
        print("No sitemaps found in index. Trying direct URL extraction...")
        recipe_urls.extend(parse_sitemap(session, SITEMAP_INDEX_URL))
    else:
        print(f"Found {len(sitemap_urls)} sitemaps")
        for sitemap_url in tqdm(sitemap_urls, desc="Parsing sitemaps"):
            recipe_urls.extend(parse_sitemap(session, sitemap_url))

    print(f"Discovered {len(recipe_urls)} recipe URLs")
    return recipe_urls


def scrape_recipe(session: RateLimitedSession, url: str) -> dict | None:
    """Scrape a single recipe and return its data."""
    try:
        response = session.get(url)
        scraper = scrape_html(response.text, url)

        # Get all available data via to_json()
        recipe_data = scraper.to_json()

        # Add metadata
        recipe_data["url"] = url
        recipe_data["scraped_at"] = datetime.now(timezone.utc).isoformat()

        return recipe_data

    except (requests.RequestException, ValueError, AttributeError, KeyError) as e:
        return {"url": url, "error": str(e)}


def save_recipe(recipe: dict, output_path: Path) -> None:
    """Append recipe to JSONL file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "a") as f:
        f.write(json.dumps(recipe, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrape recipes from allrecipes.com ethically"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum number of recipes to scrape (0 = unlimited)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/recipes.jsonl"),
        help="Output JSONL file path",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=Path("data/state.json"),
        help="State file for resumability",
    )
    args = parser.parse_args()

    # Load state
    state = ScraperState.load(args.state)
    print(f"Loaded state: {len(state.scraped_urls)} URLs already scraped")

    # Create session
    session = RateLimitedSession()

    # Discover URLs
    print("\n--- URL Discovery ---")
    all_urls = discover_recipe_urls(session)
    state.sitemap_urls_count = len(all_urls)

    # Filter out already scraped URLs
    urls_to_scrape = [url for url in all_urls if url not in state.scraped_urls]
    print(f"URLs to scrape: {len(urls_to_scrape)} (skipping {len(state.scraped_urls)} already done)")

    # Apply limit
    if args.limit > 0:
        urls_to_scrape = urls_to_scrape[: args.limit]
        print(f"Limiting to {args.limit} recipes")

    if not urls_to_scrape:
        print("No new URLs to scrape. Done!")
        return

    # Scrape recipes
    print("\n--- Scraping Recipes ---")
    print(f"Output: {args.output}")
    print(f"Estimated time: {len(urls_to_scrape) * 3.5 / 3600:.1f} hours")
    print()

    try:
        for url in tqdm(urls_to_scrape, desc="Scraping"):
            recipe = scrape_recipe(session, url)

            if recipe:
                if "error" in recipe:
                    state.failed_urls.append(
                        {"url": url, "error": recipe["error"], "attempts": MAX_RETRIES}
                    )
                else:
                    save_recipe(recipe, args.output)
                    state.total_recipes += 1

            state.scraped_urls.add(url)

            # Save state periodically
            if len(state.scraped_urls) % 100 == 0:
                state.save(args.state)

    except KeyboardInterrupt:
        print("\n\nInterrupted! Saving state...")

    finally:
        state.save(args.state)
        print(f"\nFinal state saved to {args.state}")
        print(f"Total recipes scraped: {state.total_recipes}")
        print(f"Failed URLs: {len(state.failed_urls)}")


if __name__ == "__main__":
    main()
