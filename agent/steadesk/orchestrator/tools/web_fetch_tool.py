from steadesk.orchestrator.tools.web_fetch_schema import WebFetch
from steadesk.orchestrator.registry.views import ToolResult
from steadesk.tool import Tool
from urllib.parse import urlparse
from readability import Document
from markdownify import markdownify
import asyncio
import httpx
import ipaddress
import os
import re
import socket
import time

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
FIRECRAWL_ENDPOINT = "https://api.firecrawl.dev/v2/scrape"
MAX_DOWNLOAD = 2 * 1024 * 1024  # 2MB
CACHE_TTL = 900  # 15 minutes
MAX_CACHE = 100
_cache: dict[str, tuple[float, str]] = {}

ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal"}
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")
FETCHABLE_CONTENT_TYPES = {"text/html", "text/plain", "text/markdown", "application/xhtml+xml", "application/xml", "text/xml"}

MAX_REDIRECTS = 3


def _blocked_address(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True for anything that is not a public unicast address."""
    if isinstance(addr, ipaddress.IPv6Address):
        # ::ffff:10.0.0.1 and 64:ff9b::/96 style wrappers hide an IPv4 address.
        if addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        elif addr.sixtofour:
            addr = addr.sixtofour
    return not addr.is_global or addr.is_multicast


def _check_host(url: str) -> str | None:
    """Validate scheme, hostname and every resolved IP. Returns an error message or None.

    Blocking (DNS); call through asyncio.to_thread from async code.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        return f"URL scheme '{parsed.scheme}' not allowed (only http/https)"
    hostname = parsed.hostname
    if not hostname:
        return "Invalid URL: no hostname"
    hostname_lower = hostname.lower().rstrip(".")
    if hostname_lower in BLOCKED_HOSTNAMES:
        return f"URL blocked: {hostname} is a blocked hostname"
    if any(hostname_lower.endswith(s) for s in BLOCKED_SUFFIXES):
        return f"URL blocked: {hostname} matches blocked suffix"
    try:
        infos = socket.getaddrinfo(hostname, parsed.port or None)
    except (socket.gaierror, UnicodeError, ValueError):
        return f"URL blocked: cannot resolve {hostname}"
    if not infos:
        return f"URL blocked: cannot resolve {hostname}"
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return f"URL blocked: {hostname} resolves to an unparseable address"
        if _blocked_address(addr):
            return f"URL blocked: {hostname} resolves to a private or reserved address"
    return None


# Kept for callers/tests that use the old name.
_is_url_safe = _check_host


async def _get_with_checked_redirects(client: httpx.AsyncClient, url: str) -> tuple[str, str, str]:
    """GET url, validating every redirect hop before following it and capping the body size.

    Returns (final_url, content_type, body_text).
    """
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        error = await asyncio.to_thread(_check_host, current)
        if error:
            raise ValueError(error if current == url else f"Redirect target blocked: {error}")
        async with client.stream("GET", current, headers={"User-Agent": USER_AGENT}) as resp:
            if resp.is_redirect:
                location = resp.headers.get("location")
                if not location:
                    raise ValueError("Redirect without a Location header")
                current = str(resp.url.join(location))
                continue
            resp.raise_for_status()
            ct = resp.headers.get("content-type", "")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_DOWNLOAD:
                raise ValueError("Response too large (>2MB)")
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    raise ValueError("Response too large (>2MB)")
                chunks.append(chunk)
            body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
            return current, ct, body
    raise ValueError(f"Too many redirects (>{MAX_REDIRECTS})")


def _strip_markdown(text: str) -> str:
    """Remove markdown formatting, returning plain text."""
    text = re.sub(r'#{1,6}\s+', '', text)
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', r'\1', text)
    return text.strip()


def _check_content_type(content_type: str) -> str | None:
    """Extract base content type and check if it's fetchable. Returns base type or None."""
    base = content_type.split(";")[0].strip().lower()
    if not base:
        return "text/html"  # assume HTML if missing
    for allowed in FETCHABLE_CONTENT_TYPES:
        if base == allowed:
            return base
    return None


async def _fetch_readability(url: str, extract_mode: str) -> tuple[str, str]:
    """Fetch URL and extract content using readability-lxml. Returns (content, title)."""
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        _, ct, html = await _get_with_checked_redirects(client, url)

    base_ct = _check_content_type(ct)
    if base_ct is None:
        raise ValueError(f"Unsupported content type: {ct.split(';')[0].strip()}")

    # If response is already markdown (e.g. Cloudflare llms.txt)
    if base_ct == "text/markdown":
        return html, ""

    # Plain text — return as-is
    if base_ct == "text/plain":
        return html, ""

    doc = Document(html)
    title = doc.title() or ""
    article_html = doc.summary()

    if not article_html or len(article_html.strip()) < 50:
        raise ValueError("Readability extracted no meaningful content")

    content = markdownify(article_html, strip=['img', 'script', 'style'])
    if extract_mode == "text":
        content = _strip_markdown(content)

    return content.strip(), title


async def _fetch_firecrawl(url: str, api_key: str) -> tuple[str, str]:
    """Fetch URL content via Firecrawl API. Returns (content, title)."""
    async with httpx.AsyncClient(timeout=35) as client:
        resp = await client.post(
            FIRECRAWL_ENDPOINT,
            json={
                "url": url,
                "formats": ["markdown"],
                "onlyMainContent": True,
                "timeout": 30000,
            },
            headers={"Authorization": f"Bearer {api_key}"},
        )
        resp.raise_for_status()
        data = resp.json()

    content = data.get("data", {}).get("markdown", "")
    title = data.get("data", {}).get("metadata", {}).get("title", "")
    if not content:
        raise ValueError("Firecrawl returned no content")
    return content, title


@Tool('Web Fetch', args_schema=WebFetch)
async def web_fetch(url: str, extract_mode: str = 'markdown',
                    max_chars: int = 50000, **kwargs) -> str:
    '''
    Fetch a webpage and extract its content as clean markdown or plain text.

    Use this tool to read articles, documentation, blog posts, or any web page content
    without needing to open a browser. Returns the main content with ads, navigation,
    and sidebars stripped out.

    Use web_search first to find URLs, then web_fetch to read their content.
    Use browser tool instead when you need to interact with a page (login, click, fill forms).
    '''
    # Validate URL: scheme, hostname, blocked names, private IPs
    error = await asyncio.to_thread(_check_host, url)
    if error:
        return ToolResult(is_success=False, error=error)

    # Cache check (delete expired entries on read)
    cache_key = f"{url}|{extract_mode}|{max_chars}"
    if cache_key in _cache:
        expiry, cached = _cache[cache_key]
        if time.time() < expiry:
            return cached
        del _cache[cache_key]

    content, title, extractor = "", "", ""

    # Step 1: Readability (free, local)
    try:
        content, title = await _fetch_readability(url, extract_mode)
        extractor = "readability"
    except Exception:
        pass

    # Step 2: Firecrawl fallback (commercial, only if readability failed)
    if not content:
        firecrawl_key = os.environ.get("FIRECRAWL_API_KEY", "").strip()
        if firecrawl_key:
            try:
                content, title = await _fetch_firecrawl(url, firecrawl_key)
                extractor = "firecrawl"
                if extract_mode == "text":
                    content = _strip_markdown(content)
            except Exception:
                pass

    if not content:
        return ToolResult(is_success=False, error=f"Failed to extract content from {url}")

    # Truncate if needed
    truncated = len(content) > max_chars
    if truncated:
        content = content[:max_chars] + "\n\n[Content truncated]"

    # Build output
    header = f"URL: {url}"
    if title:
        header += f"\nTitle: {title}"
    header += f"\nExtractor: {extractor}"
    output = f"{header}\n\n{content}"

    # Cache store (FIFO eviction)
    if len(_cache) >= MAX_CACHE:
        oldest = next(iter(_cache))
        del _cache[oldest]
    _cache[cache_key] = (time.time() + CACHE_TTL, output)

    return output
