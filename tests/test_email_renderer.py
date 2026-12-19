from datetime import date
from email import message_from_string, policy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paper_trackr.core import mailer, email_renderer
from paper_trackr.core.email_renderer import render_email


class EmailTests(unittest.TestCase):
    article = dict(title="A <study>", journal="Revista", author="Ana & 李",
                   source="PubMed", publication_date="2025-03-01", keyword="private-topic",
                   tldr="Short version.", abstract="Complete abstract.", link="https://example.org/1")

    def test_mime_order_and_separate_site_export(self):
        with patch.object(mailer.smtplib, "SMTP_SSL") as smtp:
            mailer.send_email([self.article], "a@example.invalid", "b@example.invalid", "secret")
        raw = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
        msg = message_from_string(raw, policy=policy.default)
        parts = list(msg.iter_parts())
        self.assertEqual([p.get_content_type() for p in parts], ["text/plain", "text/html"])
        self.assertEqual(msg["Subject"], "Your daily dose of research is here - See what's new!")
        for part in parts:
            body = part.get_content()
            self.assertIn("private-topic", body)
            self.assertIn("Revista", body)
            self.assertLess(body.index("Short version."), body.index("Complete abstract."))
            self.assertNotIn("secret", body)
        self.assertIn("Ana &amp; 李", parts[1].get_content())
        self.assertIn("A &lt;study&gt;", parts[1].get_content())
        with TemporaryDirectory() as tmp, patch.object(email_renderer, "NEWSLETTER_OUTPUT", Path(tmp)/"out.html"):
            email_renderer.save_newsletter_html([self.article])
            page = email_renderer.NEWSLETTER_OUTPUT.read_text()
            self.assertIn("private-topic", page)
            for private in ("a@example.invalid", "b@example.invalid", "secret"):
                self.assertNotIn(private, page)
            self.assertEqual(page, render_email([self.article])[2])
            self.assertIn("TL;DR", page)

    def test_saved_topic_badges_stay_with_their_articles(self):
        import re
        from html import unescape

        articles = [dict(self.article, keyword="RNA, plants & fungi"),
                    dict(self.article, keyword="soil", tldr=None),
                    dict(self.article, keyword="")]
        with TemporaryDirectory() as tmp, patch.object(email_renderer, "NEWSLETTER_OUTPUT", Path(tmp)/"out.html"):
            email_renderer.save_newsletter_html(articles)
            page = email_renderer.NEWSLETTER_OUTPUT.read_text()
        cards = page.split('<div style="padding:26px 0;border-bottom:1px solid #a9b7c9">')[1:]
        self.assertEqual(len(cards), 3)
        badges = [re.findall(r'<span style="display:inline-block;background-color:[^"]*">([^<]*)</span>', card)
                  for card in cards]
        self.assertEqual([[unescape(value) for value in badge] for badge in badges],
                         [["RNA", "plants & fungi"], ["soil"], []])

    def test_missing_fields_and_unsafe_links(self):
        article = dict(self.article, tldr=None, abstract=None, link="javascript:alert(1)")
        subject, plain, html = render_email([article, article], day=date(2025, 3, 1))
        self.assertEqual(subject, "Your daily dose of research is here - See what's new!")
        self.assertNotIn("javascript:", plain + html)
        self.assertNotIn("TL;DR", plain + html)
        self.assertEqual(html.count("Abstract unavailable."), 2)
        for tag in ("<script", "<img", "@import"):
            self.assertNotIn(tag, html)

    def test_light_editorial_order_and_static_abstract(self):
        _, plain, html = render_email([self.article])
        labels = ["Revista", "A &lt;study&gt;", "Ana &amp; 李", "private-topic",
                  "TL;DR", "Short version.", "Abstract", "Complete abstract.", "Read the paper"]
        positions = [html.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(">paper-trackr</h1>", html)
        self.assertIn('name="color-scheme" content="light"', html)
        self.assertIn('bgcolor="#edf4ff"', html)
        for token in ("Topics", "<details", "<summary", "prefers-color-scheme", "01 &nbsp; /"):
            self.assertNotIn(token, html + plain)

    def test_individual_area_colors_use_raw_keyword_before_escaping(self):
        from paper_trackr.core.generate_color import keyword_to_pastel_color

        first = dict(self.article, keyword="RNA, plants & fungi, , RNA")
        second = dict(self.article, keyword="soil, RNA", tldr=None)
        _, plain, html = render_email([first, second])
        for topic, count in (("RNA", 2), ("plants & fungi", 1), ("soil", 1)):
            self.assertEqual(html.count("background-color:" + keyword_to_pastel_color(topic)), count)
        self.assertIn("plants &amp; fungi", html)
        self.assertIn("RNA, plants & fungi", plain)
        self.assertEqual(html.count("TL;DR"), 1)
        self.assertEqual(html.count("Complete abstract."), 2)
        self.assertEqual(html.count("Read the paper"), 2)

    def test_issue_and_publication_dates_are_separate(self):
        subject, plain, html = render_email([self.article], day=date(2026, 12, 12))
        for token in ("Today's papers", "1 paper"):
            self.assertNotIn(token, subject + plain + html)
        labels = [">paper-trackr</h1>", "RESEARCH DIGEST", "12 DECEMBER 2026",
                  "Revista", "|&nbsp; 1 Mar 2025", "<h2", "Ana &amp; 李"]
        positions = [html.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(html.count("1 Mar 2025"), 1)
        self.assertIn("Revista | 1 Mar 2025", plain)

    def test_no_orphan_separator_with_partial_metadata(self):
        for row in (dict(self.article, publication_date=None),
                    dict(self.article, journal=None, source=None)):
            _, _, html = render_email([row])
            self.assertNotIn("|&nbsp;", html)
