# Agent Instructions

This file contains instructions and requirements for AI agents working on this project.

## Hard Requirements

### Package Management: uv Only

**All Python package management MUST use `uv`.** Do not use pip, pipenv, poetry, or any other package manager.

```bash
# Correct
uv add package-name
uv sync
uv run script.py

# Incorrect - DO NOT USE
pip install package-name
poetry add package-name
```

### Running Scripts

Always use `uv run` to execute Python scripts:

```bash
uv run scrape_allrecipes.py
uv run python -m module_name
```

## Project Context

This is a recipe scraping project that:
- Scrapes recipes from allrecipes.com
- Uses the `recipe-scrapers` library for parsing
- Outputs data in JSONL format
- Supports full resumability

## Key Files

- `scrape_allrecipes.py` - Main scraper script
- `ARCHITECTURE.md` - Design decisions and future options
- `pyproject.toml` - Project dependencies (managed by uv)
- `data/recipes.jsonl` - Output recipes
- `data/state.json` - Scraping progress state

## Ethical Scraping Requirements

**Rate Limiting (implemented in `RateLimitedSession`):**
- Randomized delays of 2-5 seconds between requests (uniform distribution)
- Timestamp updated after wait to ensure proper inter-request spacing
- Respects HTTP 429 rate limit responses with `Retry-After` header
- Exponential backoff on errors: 2s → 4s → 8s (max 3 retries)

**Other Requirements:**
- Uses honest User-Agent with contact information
- Does not circumvent rate limiting or bot protection
- Respects robots.txt directives
- Logs errors for manual review instead of aggressive retrying
