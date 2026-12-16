"""Fetch public pages and keep source URLs. No logins, cookies, or paywall bypasses."""

from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from app.security import USER_AGENT, assert_resolved_host_is_public

MAX_BYTES = 1_000_000
TIMEOUT = 15.0
EXTRA_PAGES = 2
SKIP_PARTS = ("/login", "/signin", "/sign-in", "/account", "/cart", "/checkout", "/auth")


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    return text[:6000]


def extract_title(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    if soup.title and soup.title.string:
        return " ".join(soup.title.string.split())[:300]
    return ""


def same_site(left: str, right: str) -> bool:
    return _host(left) == _host(right) and bool(_host(left))


def _host(url: str) -> str:
    host = (urlparse(url).netloc or "").lower()
    return host[4:] if host.startswith("www.") else host


def collect_evidence(
    *,
    company_name: str,
    company_website: str,
    company_description: str | None,
    competitors: list[dict],
    priorities: list[str],
) -> dict:
    limitations = [
        "Only public HTML pages were requested. Pricing, features, and customer counts "
        "are recorded only when they appear in those pages."
    ]
    targets = [
        ("company", company_name, company_website),
        ("competitor_1", competitors[0]["name"], competitors[0]["website"]),
        ("competitor_2", competitors[1]["name"], competitors[1]["website"]),
    ]
    pages: list[dict] = []
    with httpx.Client(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
    ) as client:
        for role, name, website in targets:
            pages.extend(_collect_site(client, role, name, website, priorities, limitations))
    for page in pages:
        page.pop("html", None)
    return {
        "pages": pages,
        "limitations": limitations,
        "self_reported_description": company_description,
        "gathered_by": "backend-inline",
    }


def _collect_site(client, role, name, website, priorities, limitations) -> list[dict]:
    home = _fetch(client, website)
    home.update({"role": role, "name": name})
    pages = [home]
    if home.get("error") or not home.get("html"):
        return pages
    robots = _robots_for(client, home["final_url"], limitations)
    extras = _pick_links(home["html"], home["final_url"], priorities)
    for link in extras[:EXTRA_PAGES]:
        if robots is not None and not robots.can_fetch(USER_AGENT, link):
            limitations.append(f"Skipped {link} because robots.txt disallows it.")
            continue
        page = _fetch(client, link)
        page.update({"role": role, "name": name})
        pages.append(page)
    return pages


def _fetch(client: httpx.Client, url: str) -> dict:
    base = {
        "requested_url": url,
        "final_url": url,
        "http_status": 0,
        "title": "",
        "text": "",
        "html": "",
        "error": None,
    }
    try:
        host = urlparse(url).hostname or ""
        assert_resolved_host_is_public(host)
        response = client.get(url)
        base["final_url"] = str(response.url)
        base["http_status"] = response.status_code
        final_host = urlparse(str(response.url)).hostname or ""
        assert_resolved_host_is_public(final_host)
        if response.status_code in (401, 403):
            base["error"] = f"HTTP {response.status_code}. Page was not used."
            return base
        if response.status_code >= 400:
            base["error"] = f"HTTP {response.status_code}."
            return base
        raw = response.content[:MAX_BYTES]
        html = raw.decode(response.encoding or "utf-8", errors="replace")
        base["html"] = html
        base["title"] = extract_title(html)
        base["text"] = html_to_text(html)
        if len(response.content) > MAX_BYTES:
            base["text"] += " [truncated]"
        return base
    except Exception as exc:
        base["error"] = str(exc)[:400]
        return base


def _robots_for(client, page_url: str, limitations) -> RobotFileParser | None:
    parsed = urlparse(page_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        response = client.get(robots_url)
        if response.status_code >= 400:
            return None
        parser = RobotFileParser()
        parser.parse(response.text.splitlines())
        return parser
    except Exception:
        limitations.append(f"robots.txt for {parsed.netloc} could not be read. Homepage text was still kept.")
        return None


def _pick_links(html: str, base_url: str, priorities: list[str]) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    keywords = ["pricing", "price", "plans", "feature", "product", "about", "customers", "solutions"]
    for priority in priorities:
        keywords = [priority.lower(), *keywords]
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = urljoin(base_url, anchor["href"].split("#")[0])
        if href in seen or not same_site(href, base_url):
            continue
        lowered = href.lower()
        if any(part in lowered for part in SKIP_PARTS):
            continue
        if urlparse(href).path.lower().endswith((".pdf", ".zip", ".png", ".jpg", ".svg")):
            continue
        score = 0
        for index, word in enumerate(keywords):
            if word and word in lowered:
                score += max(1, 20 - index)
        if score:
            seen.add(href)
            scored.append((score, href))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [href for _, href in scored]
