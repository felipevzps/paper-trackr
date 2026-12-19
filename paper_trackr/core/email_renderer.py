"""Light editorial email with individually colored research topics."""
from datetime import date
from html import escape

from paper_trackr.config.global_settings import NEWSLETTER_OUTPUT, write_private
from paper_trackr.core.generate_color import keyword_to_pastel_color
from paper_trackr.core.identifiers import article_url

SERIF = "Georgia,'Times New Roman',serif"
SANS = "Arial,Helvetica,sans-serif"
INK = "#152945"
BLUE = "#2456a6"
PALE = "#edf4ff"


def line(text, font, *, margin="0", css="", tag="p", cls=""):
    return f'<{tag} class="{cls}" style="margin:{margin};font:{font};{css}">{text}</{tag}>'


def pair(left, right, style):
    return f"""<table role="presentation" width="100%" cellspacing="0" cellpadding="0"
    style="font:{style};color:inherit"><tr><td>{left}</td>
    <td align="right" style="padding-left:8px">{right}</td></tr></table>"""


def linked(title, url, color):
    if not url:
        return title
    return f'<a href="{escape(url)}" style="text-decoration:none;color:{color}">{title}</a>'


def display_date(value):
    try:
        return date.fromisoformat(value).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return value


def render_email(articles, *, day=None):
    stamp = (day or date.today()).strftime("%d %B %Y").lstrip("0")
    subject = "Your daily dose of research is here - See what's new!"
    edition = f"paper-trackr | Research Digest · {stamp}"
    text = [edition]
    sections = []
    for article in articles:
        def field(key):
            return str(article.get(key) or "").strip()

        journal = field("journal") or field("source")
        published = display_date(field("publication_date"))
        title, author = field("title"), field("author")
        if article.get("publication_notice"):
            title = "Published from preprint: " + title
        topics = list(dict.fromkeys(t.strip() for t in field("keyword").split(",") if t.strip()))
        summary = field("tldr")
        abstract = field("abstract")
        url = article_url(field("link"))
        text.append("\n".join(filter(None, [
            " | ".join(filter(None, [journal, published])), title, author,
            ", ".join(topics), f"TL;DR: {summary}" if summary else "",
            f"Abstract: {abstract}" if abstract else "Abstract unavailable.", url,
        ])))
        sections.append(story(url, topics, *map(escape, (journal, published, title, author,
                                                         summary, abstract))))
    return subject, "\n\n".join(text), layout(escape(edition), stamp, sections)


def save_newsletter_html(articles):
    """Save the same HTML as the email without requiring SMTP credentials."""
    write_private(NEWSLETTER_OUTPUT, render_email(articles)[2])
    print("Newsletter HTML saved.")


def page(subject, body, *, width=680):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"><title>{subject}</title>
<style>
:root {{color-scheme:only light}}
@media screen and (max-width:520px) {{
  .inset {{padding:16px 19px 28px!important}}
  .mast {{font-size:39px!important;line-height:44px!important}}
  h2 {{font-size:24px!important;line-height:29px!important}}
}}
@media screen and (max-width:350px) {{
  .publication {{font-size:12px!important}}
  .publication span {{letter-spacing:.3px!important}}
}}
</style></head><body style="margin:0;padding:0;background:#ffffff">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#ffffff" style="background:#ffffff;color:{INK}">
<tr><td align="center">
<!--[if mso]><table role="presentation" width="{width}"><tr><td><![endif]-->
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:{width}px;table-layout:fixed;text-align:left;color:inherit">
<tr><td class="inset" style="padding:26px 28px 40px;overflow-wrap:anywhere;word-wrap:break-word">
{body}
</td></tr></table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table></body></html>"""


def layout(subject, stamp, sections):
    issue = pair("RESEARCH DIGEST", stamp.upper(), f"bold 12px/18px {SANS}")
    name = line("paper-trackr", f"bold 64px/70px {SERIF}", tag="h1", cls="mast",
                css=f"text-align:center;letter-spacing:-2px;color:{INK}", margin="9px 0 14px")
    head = f'<div style="padding-top:8px;border-top:5px solid {INK}">{name}</div>'
    head += f'<div style="border-top:1px solid {INK};border-bottom:3px double {INK};padding:8px 0">{issue}</div>'
    return page(subject, head + "".join(sections))


def topic_badges(topics):
    if not topics:
        return ""
    badges = "".join(
        f'<span style="display:inline-block;background-color:{keyword_to_pastel_color(topic)};'
        f'color:#101820;padding:4px 10px;margin:0 6px 6px 0;border-radius:14px;'
        f'font:13px/18px {SANS}">{escape(topic)}</span> '
        for topic in topics
    )
    return line(badges, f"14px/22px {SANS}", margin="13px 0 0")


def story(url, topics, journal, published, title, author, summary, abstract):
    metadata = (f'<span style="letter-spacing:1px;text-transform:uppercase;color:{BLUE};'
                f'font-weight:bold">{journal}</span>') if journal else ""
    if published:
        divider = "|&nbsp; " if journal else ""
        metadata += (f' <span style="white-space:nowrap;color:#596a80">'
                     f'{divider}{published}</span>')
    source = line(metadata, f"13px/20px {SANS}", cls="publication") if metadata else ""
    title = line(linked(title, url, INK), f"bold 32px/36px {SERIF}",
                 margin="10px 0", tag="h2", css="letter-spacing:-.7px")
    byline = line(author, f"14px/21px {SANS}", css="color:#506077") if author else ""
    tags = topic_badges(topics)
    note = ""
    if summary:
        note = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px">
        <tr><td bgcolor="{PALE}" style="background-color:{PALE};padding:16px 19px;border-radius:6px;color:{INK}">
        <strong style="font:bold 13px/20px {SANS};letter-spacing:1px;color:{BLUE}">TL;DR</strong>
        <p style="margin:4px 0 0;font:19px/28px {SERIF}">{summary}</p>
        </td></tr></table>"""
    if abstract:
        heading = line("Abstract", f"bold 16px/22px {SANS}", tag="h3", margin="18px 0 5px")
        body = heading + line(abstract, f"18px/28px {SERIF}", css="color:#242d39", margin="0 0 16px")
    else:
        body = line("Abstract unavailable.", f"italic 16px/24px {SERIF}", margin="12px 0")
    link = line(linked("<u>Read the paper</u> &nbsp;↗", url, BLUE), f"bold 15px/22px {SANS}") if url else ""
    return (f'<div style="padding:26px 0;border-bottom:1px solid #a9b7c9">'
            f'{source}{title}{byline}{tags}{note}{body}{link}</div>')
