# AllRecipes Scraper - Architecture Documentation

This document captures the architectural research and design decisions for the AllRecipes scraper project. Use this as a reference for future improvements.

## Project Goals

- Scrape 10,000-50,000 recipes from allrecipes.com
- Create a varied recipe repository for a pantry-matching app
- Ethical scraping without triggering rate limits
- Full resumability for long-running scrapes

## Current Implementation: Single-File Script (Option 1)

The current implementation (`scrape_allrecipes.py`) is a single-file script optimized for simplicity.

### Pros
- Easy to understand and modify
- Single file to manage
- Quick to get started

### Cons
- Harder to test individual components
- All concerns mixed together
- Difficult to extend significantly

### Implementation Details

**Classes:**
- `ScraperState` - Dataclass for persistent state with JSON serialization
- `RateLimitedSession` - HTTP session wrapper with exponential backoff

**CLI Arguments:**
- `--limit N` - Limit number of recipes to scrape (default: unlimited)
- `--output FILE` - JSONL output path (default: `data/recipes.jsonl`)
- `--state FILE` - State file path (default: `data/state.json`)

**State Management:**
- Tracks `scraped_urls` (set), `failed_urls` (list), timestamps
- Saves every 100 recipes and on interrupt (Ctrl+C)
- Enables full resumability across sessions

**Rate Limiting:**
- Randomized delays of 2-5 seconds between requests
- Respects HTTP 429 rate limit responses with Retry-After header
- Exponential backoff on errors: 2s → 4s → 8s (max 3 retries)

**Running:**
```bash
uv run scrape_allrecipes.py --limit 100  # Test with 100 recipes
uv run scrape_allrecipes.py              # Full scrape
```

---

## Future Architecture Options

### Option 2: Modular Package (Recommended for Growth)

```
allrecipes_scraper/
├── __init__.py
├── config.py        # Settings, rate limits, CLI args
├── sitemap.py       # Sitemap parsing, URL extraction
├── fetcher.py       # HTTP client, rate limiting, retries
├── parser.py        # recipe-scrapers wrapper
├── storage.py       # JSONL output + state tracking
├── progress.py      # Progress bar, ETA, stats
└── main.py          # CLI entry point

pyproject.toml
data/
├── recipes.jsonl
└── state.json
```

**When to upgrade to this:**
- Need to add multiple output formats
- Want comprehensive unit tests
- Adding new sites beyond AllRecipes
- Team collaboration

**Migration path:**
1. Extract `SitemapParser` class → `sitemap.py`
2. Extract `RateLimitedFetcher` class → `fetcher.py`
3. Extract `RecipeStorage` class → `storage.py`
4. Add CLI with argparse/click → `main.py`

### Option 3: Scrapy/Crawlee Framework

Use a production crawling framework for enterprise-scale scraping.

**Scrapy approach:**
```python
# settings.py
DOWNLOAD_DELAY = 3
RANDOMIZE_DOWNLOAD_DELAY = True
AUTOTHROTTLE_ENABLED = True
CONCURRENT_REQUESTS = 1

# spiders/allrecipes.py
class AllRecipesSpider(scrapy.Spider):
    name = 'allrecipes'

    def start_requests(self):
        yield scrapy.Request(SITEMAP_URL, callback=self.parse_sitemap)
```

**When to use:**
- Scraping multiple sites simultaneously
- Need distributed crawling
- Complex middleware requirements
- Built-in export pipelines needed

**Dependencies (via uv):**
```bash
uv add scrapy
# or
uv add crawlee
```

---

## Technical Research

### recipe-scrapers Library

**Installation (via uv):**
```bash
uv add recipe-scrapers
```

**Basic usage:**
```python
from recipe_scrapers import scrape_html

scraper = scrape_html(html_content, url)
data = scraper.to_json()  # Returns all available fields
```

**Available methods:**
- `title()` - Recipe title
- `instructions()` - Cooking instructions
- `ingredients()` - List of ingredients
- `image()` - Main image URL
- `total_time()` - Total cooking time in minutes
- `prep_time()` - Prep time in minutes
- `cook_time()` - Cook time in minutes
- `yields()` - Servings/yield
- `nutrients()` - Nutrition information dict
- `ratings()` - Recipe rating
- `author()` - Recipe author
- `cuisine()` - Cuisine type
- `category()` - Recipe category
- `to_json()` - All fields as dict

**Note:** The library only parses HTML - you must fetch it yourself.

### AllRecipes.com Structure

**Sitemap location:** `https://www.allrecipes.com/gsindex.xml`

This is a sitemap index that references multiple child sitemaps.

**Recipe URL pattern:** `https://www.allrecipes.com/recipe/{id}/{slug}/`

**Example URLs:**
- `https://www.allrecipes.com/recipe/158968/spinach-and-feta-turkey-burgers/`
- `https://www.allrecipes.com/recipe/20144/banana-banana-bread/`

### Ethical Scraping Guidelines

Based on [industry best practices](https://www.ipfly.net/blog/web-scraping-best-practices/):

1. **Rate Limiting**
   - 2-5 second delays between requests (conservative)
   - 1-2 seconds (moderate)
   - Add random jitter to avoid detection

2. **Request Patterns**
   - Randomize delays: `time.sleep(random.uniform(2, 5))`
   - Use honest User-Agent with contact info
   - Respect `Retry-After` headers

3. **Error Handling**
   - Exponential backoff: 2s → 4s → 8s → skip
   - Log failures for manual review
   - Don't hammer on errors

4. **robots.txt Compliance**
   - Check `https://www.allrecipes.com/robots.txt`
   - Respect `Crawl-delay` if specified
   - Honor `Disallow` directives

### Estimated Scraping Times

At conservative 2-5 second delays (~3.5s average):
- 1,000 recipes: ~1 hour
- 10,000 recipes: ~10 hours
- 50,000 recipes: ~50 hours (~2 days)

Recommendation: Run overnight or over a weekend.

---

## State Management for Resumability

Current implementation uses a JSON state file:

```json
{
  "scraped_urls": ["url1", "url2", ...],
  "failed_urls": [{"url": "...", "error": "...", "attempts": 3}],
  "last_updated": "2025-12-22T12:00:00Z",
  "total_recipes": 1234,
  "sitemap_urls_count": 50000
}
```

**Alternative approaches for scale:**
- SQLite database for faster lookups with large URL sets
- Redis for distributed state
- Bloom filter for memory-efficient URL deduplication

---

## Data Schema

Output JSONL format (one JSON object per line):

```json
{
  "url": "https://www.allrecipes.com/recipe/...",
  "scraped_at": "2025-12-22T12:00:00Z",
  "title": "Recipe Title",
  "ingredients": ["1 cup flour", "2 eggs", ...],
  "instructions": "Step 1...",
  "prep_time": 15,
  "cook_time": 30,
  "total_time": 45,
  "yields": "4 servings",
  "image": "https://...",
  "nutrients": {"calories": "250", ...},
  "ratings": 4.5,
  "author": "Chef Name",
  "category": "Dinner",
  "cuisine": "American"
}
```

---

## Future Enhancements

1. **Multiple output formats**
   - CSV export for spreadsheets
   - SQLite for local querying
   - PostgreSQL for production app

2. **Filtering capabilities**
   - By category/cuisine
   - By rating threshold
   - By ingredient (for testing pantry matching)

3. **Parallel scraping**
   - asyncio with aiohttp
   - Careful with rate limiting across coroutines

4. **Monitoring**
   - Prometheus metrics
   - Grafana dashboard
   - Alerting on failures

5. **Docker deployment**
   - Containerized scraper
   - Easy to run on cloud VMs

---

## References

- [recipe-scrapers documentation](https://docs.recipe-scrapers.com/)
- [recipe-scrapers GitHub](https://github.com/hhursev/recipe-scrapers)
- [Ethical Web Scraping Best Practices](https://www.ipfly.net/blog/web-scraping-best-practices/)
- [Scrapy Documentation](https://docs.scrapy.org/)
- [AllRecipes SEO Audit (March 2025)](https://www.free99seo.com/allrecipes-audit-march-2025/)
