"""
Web Search and Webpage Fetching Service.
Provides live internet search via DDGS and clean webpage extraction via BeautifulSoup.
Zero paid API keys, zero external Docker dependencies.
"""
import re
from typing import Any
import httpx
from bs4 import BeautifulSoup
from app.core.logging import get_logger

logger = get_logger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class WebSearchService:
    def __init__(self, timeout: float = 12.0):
        self.timeout = timeout

    def search(self, query: str, max_results: int = 5) -> dict[str, Any]:
        """
        Perform a live DuckDuckGo web search.
        Returns a list of search results with title, url, and snippet.
        """
        query = query.strip()
        if not query:
            return {"query": "", "results": [], "count": 0, "error": "Search query cannot be empty."}

        max_results = max(1, min(int(max_results), 10))
        logger.info(f"Executing web search for query: '{query}' (max_results={max_results})")

        try:
            from ddgs import DDGS

            ddgs = DDGS(timeout=self.timeout)
            raw_results = list(ddgs.text(query, max_results=max_results))

            results = []
            for item in raw_results:
                title = item.get("title", "").strip()
                href = item.get("href", "").strip()
                body = item.get("body", "").strip()
                if href and (title or body):
                    results.append({
                        "title": title,
                        "url": href,
                        "snippet": body,
                    })

            return {
                "query": query,
                "count": len(results),
                "results": results,
            }

        except Exception as e:
            logger.error(f"Web search failed for query '{query}': {e}")
            return {
                "query": query,
                "count": 0,
                "results": [],
                "error": f"Search failed: {str(e)}",
            }

    def fetch_page(self, url: str, max_chars: int = 4000) -> dict[str, Any]:
        """
        Fetch and extract readable plain text content from a given URL.
        Strips navigation, scripts, ads, and boilerplate elements.
        """
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            return {"url": url, "error": "Invalid URL. Must start with http:// or https://"}

        logger.info(f"Fetching webpage content for: {url}")
        try:
            headers = {
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
            with httpx.Client(timeout=self.timeout, follow_redirects=True, headers=headers) as client:
                resp = client.get(url)
                resp.raise_for_status()
                html_content = resp.text

            soup = BeautifulSoup(html_content, "html.parser")

            # Extract title
            title = ""
            if soup.title and soup.title.string:
                title = soup.title.string.strip()

            # Remove non-content elements
            for tag in soup(["script", "style", "nav", "footer", "header", "aside", "svg", "noscript", "iframe", "form"]):
                tag.decompose()

            # Look for main content container if available
            main_el = soup.find("article") or soup.find("main") or soup.find(id=re.compile(r"content|main|article", re.I)) or soup.body
            if not main_el:
                main_el = soup

            raw_text = main_el.get_text(separator="\n")

            # Clean and normalize whitespace
            lines = [line.strip() for line in raw_text.splitlines()]
            clean_lines = [line for line in lines if line]
            text = "\n".join(clean_lines)

            # Truncate if exceeding maximum limit
            is_truncated = False
            if len(text) > max_chars:
                text = text[:max_chars]
                last_nl = text.rfind("\n")
                if last_nl > max_chars * 0.8:
                    text = text[:last_nl]
                text += "\n\n... [Content truncated for length] ..."
                is_truncated = True

            return {
                "url": url,
                "title": title,
                "text": text,
                "length": len(text),
                "is_truncated": is_truncated,
            }

        except httpx.HTTPStatusError as e:
            logger.warning(f"HTTP error fetching {url}: {e.response.status_code}")
            return {"url": url, "error": f"HTTP status error: {e.response.status_code}"}
        except httpx.RequestError as e:
            logger.warning(f"Network error fetching {url}: {e}")
            return {"url": url, "error": f"Failed to connect to page: {str(e)}"}
        except Exception as e:
            logger.error(f"Unexpected error fetching {url}: {e}")
            return {"url": url, "error": f"Error parsing page: {str(e)}"}


web_search_service = WebSearchService()
