"""A strict allowlist HTML sanitiser for the email content LAS pushes to the Notification Center (notification_center.py).

No sanitiser library (bleach, nh3) is installed in the backend's venv, so this is built on the standard library's html.parser:
the input is parsed and a new document is written out from it, keeping only

    p br b strong i em u ul ol li table thead tbody tr th td a span div h1 h2 h3 h4

with no attributes except an <a>'s href (http:, https: or mailto: only; anything else, javascript: included, is dropped) and
a table cell's colspan / rowspan (digits only). Every other tag is dropped but its text kept, except script, style, iframe and
the other active or hidden elements in _DROP_WITH_CONTENT, which are dropped with everything inside them. Comments,
declarations and processing instructions are dropped. Text and attribute values are re-escaped on the way out, so the
output is well-formed and never carries markup the allowlist did not write itself.

    is_html(body)    whether a body is HTML (else it is plain text and returned as text)
    sanitise(html)   the safe HTML
    text_of(html)    the readable text of an HTML body, whitespace collapsed (for a one-line summary)
"""
import re
from html import escape
from html.parser import HTMLParser

ALLOWED = frozenset({
    "p", "br", "b", "strong", "i", "em", "u", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td",
    "a", "span", "div", "h1", "h2", "h3", "h4",
})
VOID = frozenset({"br"})
_DROP_WITH_CONTENT = frozenset({
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "noscript", "noembed", "noframes",
    "template", "svg", "math", "head", "title", "textarea", "select", "option", "xmp", "plaintext", "canvas", "audio", "video",
})
_BLOCKS = frozenset({"p", "br", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "table", "ul", "ol"})
_SCHEMES = ("http://", "https://", "mailto:")
_INVISIBLE = re.compile(r"[\x00-\x20\x7f-\x9f\u200b-\u200f\u2028\u2029\ufeff]+")
# A body is HTML when it has a real HTML tag (so plain text such as "when x<y and z>w" stays text).
_TAG = re.compile(
    r"<!--|<!doctype|<\s*/?\s*(?:html|head|body|p|br|div|span|a|b|i|u|em|strong|table|thead|tbody|tfoot|tr|td|th|ul|ol|li|"
    r"h[1-6]|img|font|style|script|iframe|meta|link|title|center|hr|section|article|header|footer|blockquote|pre|code|"
    r"small|sup|sub|label|form|input|button|svg|object|embed|base|frame|frameset|textarea|select|option)\b[^>]*>",
    re.I,
)


def is_html(body):
    return bool(body) and bool(_TAG.search(body))


_DOCUMENT = re.compile(r"^\s*(?:<!--.*?-->\s*)*(?:<!doctype\s+html|<html[\s>])", re.I | re.S)


def is_document(body):
    """Whether a body is a complete, self-contained HTML page (starts with a doctype or <html>), as opposed to a fragment.

    A page like that carries its own <style> and layout, which sanitise() would strip. It is therefore NOT sanitised here:
    it is returned as sent, for the browser to show in a sandboxed frame of its own (no scripts, no network but https images, no access to
    the portal: components/common/EmailFrame.jsx), with the page's markup scrubbed again there before it is drawn."""
    return bool(body) and bool(_DOCUMENT.match(body))


def safe_href(value):
    """The link if it is http(s) or mailto, else None (javascript:, data:, vbscript:, relative and odd ones are refused)."""
    href = str(value or "").strip()
    compact = _INVISIBLE.sub("", href).lower()
    if not compact.startswith(_SCHEMES) or _INVISIBLE.search(href.strip()):
        return None
    return href


class _Sanitiser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.open = []      # allowed tags written and not yet closed
        self.dropping = []  # the drop-with-content elements we are inside

    def handle_starttag(self, tag, attrs):
        if self.dropping:
            if tag in _DROP_WITH_CONTENT:
                self.dropping.append(tag)
            return
        if tag in _DROP_WITH_CONTENT:
            self.dropping.append(tag)
            return
        if tag not in ALLOWED:
            return
        kept = []
        for name, value in attrs:
            if tag == "a" and name == "href":
                href = safe_href(value)
                if href:
                    kept.append(("href", href))
            elif tag in ("td", "th") and name in ("colspan", "rowspan") and str(value or "").isdigit() and len(value) <= 3:
                kept.append((name, value))
        if tag == "a" and kept:
            kept += [("target", "_blank"), ("rel", "noopener noreferrer nofollow")]
        self.out.append("<" + tag + "".join(f' {name}="{escape(value, quote=True)}"' for name, value in kept) + ">")
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if not self.dropping and tag in ALLOWED and tag not in VOID:
            self.handle_endtag(tag)
        elif self.dropping and tag in _DROP_WITH_CONTENT and self.dropping[-1] == tag:
            self.dropping.pop()

    def handle_endtag(self, tag):
        if self.dropping:
            if tag in self.dropping:
                while self.dropping and self.dropping.pop() != tag:
                    pass
            return
        if tag in self.open:
            while self.open:
                last = self.open.pop()
                self.out.append(f"</{last}>")
                if last == tag:
                    break

    def handle_data(self, data):
        if not self.dropping:
            self.out.append(escape(data, quote=False))

    # Comments, <!DOCTYPE>, <?...?> and <![CDATA[...]]> are never written out.
    def handle_comment(self, data):
        pass

    def handle_decl(self, decl):
        pass

    def handle_pi(self, data):
        pass

    def unknown_decl(self, data):
        pass

    def result(self):
        self.close()
        self.out.extend(f"</{tag}>" for tag in reversed(self.open))
        self.open = []
        return "".join(self.out).strip()


def sanitise(html):
    if not html:
        return ""
    parser = _Sanitiser()
    parser.feed(str(html))
    return parser.result()


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.dropping = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self.dropping += 1
        elif tag in _BLOCKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self.dropping = max(0, self.dropping - 1)
        elif tag in _BLOCKS:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.dropping:
            self.parts.append(data)


def text_of(html):
    if not html:
        return ""
    parser = _Text()
    parser.feed(str(html))
    parser.close()
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()
