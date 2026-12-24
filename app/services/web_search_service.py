"""
Web Search and Webpage Fetching Service.
Provides live internet search via DDGS and clean webpage extraction via BeautifulSoup.
Zero paid API keys, zero external Docker dependencies.
"""
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
from app.core.logging import get_logger

logger = get_logger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def _validate_public_url(url: str) -> tuple[bool, str]:
    """Allow only http(s) URLs whose hostnames resolve exclusively to public global IPs (SSRF guard)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False, "Invalid URL. Must start with http:// or https://"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Invalid URL: missing hostname."
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False, "Access to local or internal hosts is blocked."
    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        return False, f"Could not resolve hostname '{host}': {exc}"
    if not addr_infos:
        return False, f"Could not resolve hostname '{host}'."
    for info in addr_infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False, f"Invalid resolved IP address: {ip_str}"
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return False, "Access to private, loopback, or reserved IP addresses is blocked."
    return True, ""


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
        is_safe, err = _validate_public_url(url)
        if not is_safe:
            return {"url": url, "error": err}

        logger.info(f"Fetching webpage content for: {url}")
        try:
            headers = {
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
            current_url = url
            with httpx.Client(timeout=self.timeout, follow_redirects=False, headers=headers) as client:
                for _hop in range(5):
                    resp = client.get(current_url)
                    if resp.status_code in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("location")
                        if not loc:
                            break
                        next_url = urljoin(current_url, loc.strip())
                        ok_redir, err_redir = _validate_public_url(next_url)
                        if not ok_redir:
                            return {"url": url, "error": f"Redirect blocked: {err_redir}"}
                        current_url = next_url
                        continue
                    break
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
