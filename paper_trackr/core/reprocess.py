"""Local operations on one day of saved articles. No search or delivery."""
from contextlib import closing
from datetime import date
import sqlite3

from paper_trackr.config.global_settings import NEWSLETTER_OUTPUT, write_private
from paper_trackr.summarizers.scitldr import settings
from paper_trackr.summarizers.scitldr.backend import SciTLDRSummarizer
from . import db_utils, summary_store
from .email_renderer import render_email


def add_parser(commands):
    parser = commands.add_parser("summaries", help="process saved articles without search or email")
    parser.add_argument("--date", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="local date added to the library")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--missing", action="store_true", help="fill only missing summaries")
    mode.add_argument("--regenerate", action="store_true", help="regenerate and retain previous text")
    parser.add_argument("--html", action="store_true", help="save a separate dated HTML preview")
    settings.add_options(parser)


def _rows(day):
    with closing(db_utils.open_library()) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("""
            SELECT a.id, a.title, a.author, a.source, a.abstract, a.link, a.tldr,
                   c.published_at AS publication_date, s.journal
            FROM articles a
            JOIN article_classification c ON c.article_id=a.id
            LEFT JOIN article_sources s ON s.article_id=a.id
            WHERE substr(a.date_added, 1, 10) = ?
            ORDER BY c.published_at DESC, a.id
        """, (day.isoformat(),))]


def handle(args, parser):
    generate = args.missing or args.regenerate
    if not generate and not args.html:
        parser.error("Select --missing, --regenerate or --html.")
    if generate and getattr(args, "tldr", None) is False:
        parser.error("Summary generation conflicts with --no-tldr.")
    if not generate and settings.overrides(args):
        parser.error("Use summary options only with --missing or --regenerate.")
    try:
        rows = _rows(args.date)
        if not rows:
            print("No articles saved on this date.")
            return
        if generate:
            args.tldr = True
            provider = SciTLDRSummarizer(options=settings.resolve(args, parser))
            saved, requested = summary_store.update(rows, provider, regenerate=args.regenerate)
            print(f"Saved {saved} of {requested} requested summaries.")
            if args.html:
                rows = _rows(args.date)
        if args.html:
            output = NEWSLETTER_OUTPUT.with_name(f"paper-trackr-{args.date.isoformat()}.html")
            _, _, preview = render_email(rows, day=args.date)
            write_private(output, preview)
            print(f"Saved {output.name}")
        if generate and saved < requested:
            raise SystemExit("Some summaries were unavailable or changed concurrently. Existing text was kept.")
    except (OSError, sqlite3.Error) as error:
        raise SystemExit(f"Local summary operation failed ({type(error).__name__}).") from None
