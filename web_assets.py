"""Snapshot layout HTML and CSS without executing scripts or crawling hyperlinks."""

from base64 import b64encode
from html import unescape
from html.parser import HTMLParser
import ipaddress
import mimetypes
from pathlib import Path
import re
import socket
from urllib.parse import urljoin, urlsplit, urldefrag, unquote
from urllib.request import HTTPRedirectHandler, build_opener, url2pathname

MEDIA = set(
    "svg svgz jpg jpeg webp gif png bmp ico tif tiff avif woff woff2 otf ttf eot mp4 webm mp3 ogg wav".split()
)
WEB = MEDIA | {"html", "htm", "css", "js", "mjs"}
LIMIT = 16 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url):
    """Fetch one public HTTPS asset without cookies or automatic redirects."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.port not in (443, None)
    ):
        raise ValueError("Only public HTTPS assets are supported.")
    for info in socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("Non-public web resource.")
    with build_opener(_NoRedirect()).open(url, timeout=10) as response:
        return response.read(LIMIT + 1), response.headers.get_content_type()


def as_uri(data, mime):
    return "data:" + mime + ";base64," + b64encode(data).decode("ascii")


class Web:
    def __init__(self, base, warnings, online, tick):
        self.base = Path(base).resolve().as_uri().rstrip("/") + "/"
        self.warnings = warnings
        self.online = online
        self.tick = tick
        self.cache = {}
        self.pending = set()
        self.total = 0
        self.families = set()
        self.dynamic = None
        self.fonts = True
        self.expanded = 0

    def read(self, url, kind):
        self.tick()
        parts = urlsplit(url)
        ext = Path(unquote(parts.path)).suffix.lower().lstrip(".")
        if not self.fonts and ext in {"woff", "woff2", "ttf", "otf", "eot", "ttc"}:
            raise ValueError("Font collection disabled.")
        if parts.scheme == "file" and not parts.netloc:
            if ext not in WEB:
                raise ValueError("Unsupported web file.")
            path = Path(url2pathname(parts.path))
            if not path.is_file() or path.stat().st_size > LIMIT:
                raise ValueError("Missing or oversized web file.")
            data = path.read_bytes()
            mime = mimetypes.guess_type(str(path))[0]
        elif parts.scheme == "https" and self.online:
            data, mime = download(url)
            if b"[%" in data and (mime.startswith("text/") or mime == "image/svg+xml"):
                raise ValueError("Remote markup containing project expressions is not embedded.")
        else:
            raise ValueError("External resource.")
        mime = mime or "application/octet-stream"
        if len(data) > LIMIT or self.total + len(data) > 64 * 1024 * 1024:
            raise ValueError("Web snapshot limit exceeded.")
        self.total += len(data)
        if not self.fonts and ("font" in mime or mime == "application/vnd.ms-fontobject"):
            raise ValueError("Font collection disabled.")
        if kind == "html" and mime not in ("text/html", "application/xhtml+xml"):
            raise ValueError("Expected HTML.")
        if kind == "css" and mime != "text/css":
            raise ValueError("Expected CSS.")
        return data, mime

    def resource(self, ref, base, kind="media"):
        ref = unescape(ref.strip())
        if not ref or ref.lower().startswith(("data:", "#", "base64:")):
            return ref
        url, fragment = urldefrag(urljoin(base, ref))
        key = (url, kind)
        if urlsplit(base).scheme != "file" and urlsplit(url).scheme == "file":
            raise ValueError("Web page refers to a local file.")
        if key not in self.cache:
            if (
                key in self.pending
                or len(self.pending) >= 10
                or len(self.cache) >= 256
                or "[%" in ref
            ):
                raise ValueError("Dynamic or recursive web asset.")
            self.pending.add(key)
            try:
                data, mime = self.read(url, kind)
                if mime == "text/css":
                    data = self.css(data.decode("utf-8-sig"), url).encode()
                elif mime in ("text/html", "application/xhtml+xml"):
                    data = self.html(data.decode("utf-8-sig"), url).encode()
                elif mime == "image/svg+xml":
                    data = self.svg(data.decode("utf-8-sig"), url).encode()
                if len(data) > LIMIT * 4:
                    raise ValueError("Expanded web asset too large.")
                self.cache[key] = as_uri(data, mime)
            finally:
                self.pending.remove(key)
        self.expanded += len(self.cache[key])
        if self.expanded > 128 * 1024 * 1024:
            raise ValueError("Expanded HTML snapshot limit exceeded.")
        return self.cache[key] + ("#" + fragment if fragment else "")

    def replace(self, ref, base, kind="media"):
        try:
            if "[%" in ref and self.dynamic and kind == "media":
                return self.dynamic(unescape(ref), base)
            return self.resource(ref, base, kind)
        except (ValueError, OSError):
            self.warnings.add("Some HTML, CSS or SVG resources could not be embedded.")
            return ref

    def css(self, text, base):
        for family in re.findall(r"font-family\s*:\s*([^;}]+)", text, re.I):
            self.families.add(family.split(",")[0].strip(" ' \""))
        text = re.sub(
            r"""@import\s+(['"])(.*?)\1""",
            lambda m: '@import "' + self.replace(m[2], base, "css") + '"',
            text,
            flags=re.I,
        )
        return re.sub(
            r"""url\(\s*(['"]?)(.*?)\1\s*\)""",
            lambda m: "url(" + m[1] + self.replace(m[2], base) + m[1] + ")",
            text,
            flags=re.I,
        )

    def svg(self, text, base):
        text = re.sub(
            r"""(\b(?:xlink:)?href\s*=\s*)(['"])(.*?)\2""",
            lambda m: m[1] + m[2] + self.replace(m[3], base) + m[2],
            text,
            flags=re.I,
        )
        return self.css(text, base) if "url(" in text else text

    def html(self, text, base):
        parser = _Markup(self, base, text)
        parser.feed(text)
        parser.close()
        for start, end, value in reversed(parser.edits):
            text = text[:start] + value + text[end:]
        return text


class _Markup(HTMLParser):
    # Edit source ranges, preserving expressions, script text and existing entities.
    def __init__(self, web, base, text):
        super().__init__(convert_charrefs=False)
        self.web, self.base = web, base
        self.offsets = [0] + [m.end() for m in re.finditer("\n", text)]
        self.edits = []
        self.style = False

    def edit(self, old, new):
        if old != new:
            line, col = self.getpos()
            start = self.offsets[line - 1] + col
            self.edits.append((start, start + len(old), new))

    def handle_starttag(self, tag, attrs):
        self.style = tag == "style"
        attrs = dict(attrs)
        if tag == "base" and attrs.get("href"):
            target = urljoin(self.base, attrs["href"])
            if urlsplit(target).scheme == urlsplit(self.base).scheme:
                self.base = target
            self.web.warnings.add("Check hyperlinks using an HTML base URL.")
        if tag == "script":
            self.web.warnings.add("Check script-generated content.")

        def attr(m):
            name = m[2].lower()
            value = m[4] if m[3] else m[5]
            if name == "srcset":
                if "data:" in value or "[%" in value:
                    self.web.warnings.add("Check responsive image sources.")
                    return m[0]
                candidates = []
                for candidate in value.split(","):
                    pieces = candidate.split()
                    if pieces:
                        candidates.append(
                            " ".join([self.web.replace(pieces[0], self.base), *pieces[1:]])
                        )
                new = ", ".join(candidates)
            elif name == "style":
                new = self.web.css(value, self.base)
            elif (
                name == "href"
                and tag == "link"
                and "stylesheet" in (attrs.get("rel") or "").lower()
            ):
                new = self.web.replace(value, self.base, "css")
            elif (
                name in ("src", "poster")
                or (name in ("href", "xlink:href") and tag == "image")
                or (name == "data" and tag == "object")
            ):
                new = self.web.replace(value, self.base)
            else:
                return m[0]
            if new == value:
                return m[0]
            if "[%" in new:
                return m[1] + (m[3] or '"') + new + (m[3] or '"')
            return m[1] + '"' + new.replace('"', "&quot;") + '"'

        old = self.get_starttag_text()
        self.edit(
            old,
            re.sub(r"""(\s+([\w:-]+)\s*=\s*)(?:(['"])(.*?)\3|([^\s>]+))""", attr, old, flags=re.S),
        )

    def handle_data(self, data):
        if self.style:
            self.edit(data, self.web.css(data, self.base))

    def handle_endtag(self, tag):
        if tag == "style":
            self.style = False
