"""Legacy HTML structure consumed by the website converter."""
from datetime import datetime
from html import escape
from pathlib import Path
import re

from paper_trackr.core.generate_color import keyword_to_pastel_color


def generate_article_html(articles, *, show_topics=True):
    html_parts = []

    for a in articles:
        abstract = escape(a["abstract"].strip())
        # Structured abstracts may already start with a Background heading.
        clean_abstract = re.sub(r"<.*?>", "", a["abstract"]).strip()

        tldr_html = ""

        if "tldr" in a and a["tldr"]:
            tldr_html = (
                f'<p style="font-size: 16px; text-align: justify; margin-bottom: 10px;">'
                f'<span style="font-weight: bold; font-size: 16px;">tl;dr:</span> {escape(a["tldr"])}</p>'
            )

        if clean_abstract.lower().startswith("background"):
            abstract_html = f'<p style="font-size: 16px; text-align: justify;">{abstract}</p>'
        else:
            abstract_html = (
                '<p style="font-size: 16px; text-align: justify;">'
                f'<span style="font-weight: bold; font-size: 16px;">Abstract:</span> {abstract}</p>'
            )

        formatted_abstract = tldr_html + abstract_html
        publication = (a.get("journal") or "").strip() or a["source"]

        topic = ""
        if show_topics and a.get("keyword"):
            color = keyword_to_pastel_color(a["keyword"])
            topic = (f'<p><span style="background-color: {color}; color: #000000; padding: 4px 8px; '
                     'border-radius: 12px; font-size: 14px; box-shadow: 0px 1px 3px rgba(0, 0, 0, 1);">'
                     f'{escape(str(a["keyword"]))}</span></p>')

        article_html = f"""
            <div style="margin-bottom: 30px;">
                <h2 style="color: #000000; font-size: 22px;">{escape(str(a["title"]))}</h2>
                <p style="font-size: 14px; text-align: justify; margin-top: -10px; margin-bottom: 10px;"> {escape(str(a["author"]))}</p>

                <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="font-size:16px; margin-bottom: 12px;">
                    <tr>
                        <td align="left" style="font-style: italic;">
                            Source: {escape(str(publication))}
                        </td>
                        <td align="right" style="font-style: italic;">
                            Published: {escape(str(a.get("publication_date") or ""))}
                        </td>
                    </tr>
                </table>

                {topic}
                {formatted_abstract}
                <p><a href="{escape(str(a["link"]))}" style="color: #1a0dab; font-size: 16px;">Read full paper</a></p>
            </div>
            <hr style="border: none; border-top: 1px solid #ccc;">
        """
        html_parts.append(article_html)

    return "\n".join(html_parts)


# create updated html body
def compose_email_body(template_path, articles, *, day=None, show_topics=True):
    today = (day or datetime.now()).strftime("%A, %d %B %Y")
    template = Path(template_path).read_text(encoding="utf-8")
    articles_html = generate_article_html(articles, show_topics=show_topics)
    return template.replace("{{ date }}", today).replace("{{ articles_html }}", articles_html)
