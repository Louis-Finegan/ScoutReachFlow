"""Bounded first-party retrieval; discovery results are never contact evidence."""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from .core import WorkflowError, digest, domain, one_line, positive_int, stamp
from . import __version__

USER_AGENT = f"ScoutReachFlow/{__version__}"
MAX_BYTES = 500000
FETCH_POLICY_VERSION = "public-https-robots-v2"


class FetchError(WorkflowError):
    pass


class NoAPIRedirect(HTTPRedirectHandler):
    """Never forward API credentials or request bodies to a redirected endpoint."""
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def api_json(url, payload=None, headers=None):
    """Only called with hardcoded service endpoints. Never log response bodies on errors."""
    if urlsplit(url).scheme != "https":
        raise WorkflowError("External API endpoints must use HTTPS.")
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={"Accept": "application/json", **(headers or {})})
    try:
        with build_opener(NoAPIRedirect()).open(request, timeout=60) as response:
            raw = response.read(4000001)
            if len(raw) > 4000000:
                raise WorkflowError("API response exceeded the size limit.")
            return json.loads(raw)
    except Exception as exc:
        # A provider error may echo a credential or private prompt. Preserve only its class.
        raise WorkflowError(f"External API failed ({type(exc).__name__}). No automatic retry was made.") from None


def public_addresses(host):
    try:
        addresses = list(dict.fromkeys(item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    except OSError:
        raise FetchError("Company DNS lookup failed.") from None
    if not addresses:
        raise FetchError("Only public unicast Internet addresses may be fetched.")
    for value in addresses:
        address = ipaddress.ip_address(value)
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global or address.is_multicast or getattr(address, "is_site_local", False):
            raise FetchError("Only public unicast Internet addresses may be fetched.")
    return addresses


class PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to the address we checked, retaining hostname TLS verification."""
    def connect(self):
        address = public_addresses(self.host)[0]
        raw = socket.create_connection((address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def fetch_public(url, allowed_domain, can_fetch=None):
    for _ in range(4):
        parsed = urlsplit(url)
        if domain(url) != allowed_domain or parsed.scheme != "https":
            raise FetchError("A redirect left the verified company domain.")
        if can_fetch is not None and not can_fetch(url):
            raise FetchError("The page or redirect target is disallowed by robots.txt.")
        host = parsed.hostname.encode("idna").decode("ascii")
        connection = PinnedHTTPS(host, timeout=15, context=ssl.create_default_context())
        path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        try:
            connection.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain"})
            response = connection.getresponse()
            status, headers = response.status, dict((k.lower(), v) for k, v in response.getheaders())
            if status in (301, 302, 303, 307, 308):
                url = urljoin(url, headers.get("location", ""))
                continue
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise FetchError("Page exceeded the retrieval size limit.")
            return status, headers, data, url
        except (OSError, http.client.HTTPException, ValueError):
            raise FetchError("Company page retrieval failed.") from None
        finally:
            connection.close()
    raise FetchError("Too many page redirects.")


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self.emails = [], [], []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden += 1
        if tag == "a":
            href = dict(attrs).get("href", "")
            if href.startswith("mailto:"):
                self.emails.append(href[7:].split("?", 1)[0])
            elif href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(" ".join(data.split()))


class CompanyFetcher:
    def __init__(self, host):
        self.host = host
        self.root = f"https://{host}/"
        self.robots = None
        self.last_request = 0.0
        self.delay = 0.2

    def check_robots(self):
        status, _, data, _ = fetch_public(urljoin(self.root, "robots.txt"), self.host)
        if status in (404, 410):
            data = b"User-agent: *\nAllow: /"
        elif status != 200:
            raise FetchError("robots.txt could not be checked; company retrieval was held.")
        self.robots = RobotFileParser()
        self.robots.parse(data.decode("utf-8", errors="replace").splitlines())
        delay = self.robots.crawl_delay(USER_AGENT) or self.robots.crawl_delay("*") or 0
        rate = self.robots.request_rate(USER_AGENT) or self.robots.request_rate("*")
        if rate:
            delay = max(delay, rate.seconds / rate.requests)
        if delay > 2:
            raise FetchError("The site's crawl delay exceeds this small runner's limit.")
        self.delay = max(0.2, delay)
        self.last_request = time.monotonic()

    def page(self, url, max_chars):
        if not self.robots.can_fetch(USER_AGENT, url):
            raise FetchError("The page is disallowed by robots.txt.")
        time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        try:
            status, headers, data, final = fetch_public(
                url, self.host, can_fetch=lambda candidate: self.robots.can_fetch(USER_AGENT, candidate))
        finally:
            self.last_request = time.monotonic()
        if status != 200:
            raise FetchError(f"Page returned HTTP {status}.")
        content_type = headers.get("content-type", "").lower()
        if not any(t in content_type for t in ("text/html", "text/plain", "application/xhtml+xml")):
            raise FetchError("Only text and HTML company pages are supported.")
        parser = PageText()
        parser.feed(data.decode("utf-8", errors="replace"))
        contact_text = " ".join("Published mailto: " + item for item in dict.fromkeys(parser.emails))
        # Keep published addresses even when the main document needs truncating.
        text = (contact_text[:1000] + "\n" + " ".join(parser.parts))[:max_chars].strip()
        source = {"id": digest(final)[:12], "url": final, "checked_at": stamp(),
                  "text": text, "content_hash": digest(text)}
        return source, parser.links

    def collect(self, max_pages, max_chars):
        sources, errors = [], []
        try:
            self.check_robots()
            first, links = self.page(self.root, max_chars)
            sources.append(first)
        except WorkflowError as exc:
            return {"sources": [], "errors": [str(exc)]}
        candidates = []
        for href in links:
            candidate = urljoin(self.root, href).split("#", 1)[0]
            try:
                if domain(candidate) == self.host and any(x in urlsplit(candidate).path.lower() for x in (
                    "contact", "career", "jobs", "about", "team")):
                    candidates.append(candidate)
            except (WorkflowError, ValueError):
                continue
        candidates.extend(urljoin(self.root, p) for p in ("careers", "contact", "about"))
        seen = {self.root, first["url"]}
        attempted = 1
        for candidate in dict.fromkeys(candidates):
            if attempted >= max_pages:
                break
            if candidate in seen:
                continue
            seen.add(candidate)
            attempted += 1
            try:
                source, _ = self.page(candidate, max_chars)
                if source["id"] not in {s["id"] for s in sources}:
                    sources.append(source)
            except WorkflowError as exc:
                errors.append(str(exc))
        return {"sources": sources, "errors": errors}


class BraveSearch:
    identity = "brave-web-v1"
    result_limit = 10

    def search(self, query, count=10):
        key = os.environ.get("BRAVE_SEARCH_API_KEY", "")
        if not key:
            raise WorkflowError("Set BRAVE_SEARCH_API_KEY or supply a seed JSON file.")
        data = api_json("https://api.search.brave.com/res/v1/web/search?" + urlencode({
            "q": query, "count": count, "text_decorations": "false", "result_filter": "web"}),
            headers={"X-Subscription-Token": key})
        return [{"url": row["url"], "title": row.get("title", "")} for row in data.get("web", {}).get("results", [])]


class YCombinatorSearch:
    """Key-free discovery from YC's public directory, never contact evidence."""
    endpoint = "https://api.ycombinator.com/v0.1/companies"

    def __init__(self, settings=None):
        settings = settings or {}
        self.max_pages = settings.get("max_pages_per_query", 2)
        self.status = settings.get("status", "Active")
        self.locations = [term.strip().casefold() for term in settings.get("locations", [])]
        self.max_team_size = settings.get("max_team_size")
        self.hiring_only = settings.get("hiring_only", False)
        self.result_limit = 250
        self.identity = "yc-directory-v0.1:" + digest([
            self.max_pages, self.status, self.locations, self.max_team_size, self.hiring_only])

    def candidate(self, row):
        if not isinstance(row, dict) or row.get("status") != self.status:
            return None
        if self.max_team_size is not None:
            size = row.get("teamSize")
            # Zero and missing sizes are unknown, not proof of a small team.
            if type(size) is not int or not 1 <= size <= self.max_team_size:
                return None
        if self.locations:
            places = [place.casefold() for key in ("locations", "regions")
                      for place in (row.get(key) if isinstance(row.get(key), list) else [])
                      if isinstance(place, str)]
            if not any(term in place for term in self.locations for place in places):
                return None
        if self.hiring_only and (not isinstance(row.get("badges"), list) or "isHiring" not in row["badges"]):
            return None
        website = row.get("website")
        if not isinstance(website, str) or not website.strip():
            return None
        try:
            parsed = urlsplit(website.strip())
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
                return None
            if parsed.port not in (None, 80 if parsed.scheme == "http" else 443):
                return None
            # YC often lists http:// URLs. Use only their hostname; retrieval still requires HTTPS.
            host = domain("https://" + parsed.hostname)
        except (WorkflowError, ValueError, UnicodeError):
            return None
        try:
            name = one_line(row.get("name"), "YC company name")
        except WorkflowError:
            name = host
        slug = row.get("slug", "")
        directory_url = "https://www.ycombinator.com/companies"
        if isinstance(slug, str) and slug and all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in slug):
            directory_url += "/" + slug
        return {"url": f"https://{host}/", "title": name, "company_name": name,
                "discovery": {"provider": "yc", "url": directory_url, "checked_at": stamp()}}

    def search(self, query, count=10):
        positive_int(count, "YC result limit", 250)
        results, seen = [], set()
        for page in range(1, self.max_pages + 1):
            data = api_json(self.endpoint + "?" + urlencode({"q": query, "status": self.status, "page": page}),
                            headers={"User-Agent": USER_AGENT})
            if not isinstance(data, dict) or not isinstance(data.get("companies"), list):
                raise WorkflowError("YC returned an invalid directory response.")
            total = data.get("totalPages")
            if type(data.get("page")) is not int or data["page"] != page or type(total) is not int or total < 0:
                raise WorkflowError("YC returned invalid directory pagination.")
            rows = data["companies"]
            if len(rows) > 100 or (rows and total < page):
                raise WorkflowError("YC returned inconsistent directory pagination.")
            for row in rows:
                candidate = self.candidate(row)
                if candidate and candidate["url"] not in seen:
                    seen.add(candidate["url"])
                    results.append(candidate)
                    if len(results) >= count:
                        return results
            # Never follow a server-supplied nextPage URL; rebuild the fixed endpoint instead.
            if not rows or page >= total:
                break
        return results


def create_discovery(config):
    settings = config.get("discovery", {"provider": "brave"})
    if settings["provider"] == "yc":
        return YCombinatorSearch(settings)
    if settings["provider"] == "brave":
        return BraveSearch()
    raise WorkflowError("discovery.provider must be yc or brave.")
