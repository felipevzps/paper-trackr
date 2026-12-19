import argparse
import sys
from pathlib import Path

import requests

from paper_trackr.core import delivery, enrichment, newsletter, publications, reprocess
from paper_trackr.core.db_utils import init_db, check_library, accept_journal_article, articles_since
from paper_trackr.core.biorxiv_request import search_biorxiv
from paper_trackr.core.pubmed_request import search_pubmed
from paper_trackr.core.epmc_request import JOURNALS, search_epmc, search_journal
from paper_trackr.core.mailer import send_email
from paper_trackr.core.email_renderer import save_newsletter_html
from paper_trackr.core.configure_email import configure_email_accounts, get_email_config
from paper_trackr.core.manage_query import load_search_queries, manage_user_queries
from paper_trackr.core.pipeline import prepare_newsletter
from paper_trackr.summarizers.scitldr import settings
from paper_trackr.summarizers.scitldr.backend import SciTLDRSummarizer
from paper_trackr.summarizers.scitldr.management import add_models_parser, handle_models

# handle logic for subcommand manage
def handle_manage(args):
    manage_user_queries(args)
    sys.exit(0)
    
# search for articles using saved queries
def run_search(search_queries, limit, days, *, accept_journal=None, report=None):
    new_articles = []
    print("Starting paper-trackr search...")

    for i, query in enumerate(search_queries, start=1):
        keywords = query["keywords"]
        authors = query["authors"]
        sources = query["sources"]

        print(f"\nQuery {i}:")
        print(f"    sources: {', '.join(sources)}\n")

        if query.get("journals"):
            for journal in query["journals"]:
                failed = False

                def unavailable():
                    nonlocal failed
                    failed = True

                new_articles.extend(search_journal(journal, keywords, authors, days, limit,
                                                   accept=accept_journal, on_failure=unavailable))
                if report:
                    report.record("EuropePMC", not failed)
            continue

        for source, search, args in (
            ("bioRxiv", search_biorxiv, (keywords, authors)),
            ("PubMed", search_pubmed, (keywords, authors, days)),
            ("EuropePMC", search_epmc, (keywords, authors, days)),
        ):
            if source not in sources:
                continue
            print(f"    Searching {source}...")
            try:
                new_articles.extend(search(*args)[:limit])
                if report:
                    report.record(source, True)
            except requests.RequestException as exc:
                if report:
                    report.record(source, False)
                # Avoid logging URLs, which can contain private search terms.
                reason = type(exc.__cause__ or exc).__name__
                status = f", HTTP {exc.response.status_code}" if exc.response is not None else ""
                print(f"    [WARNING] Query {i}: {source} unavailable "
                      f"({reason}{status}). Keeping other results.")

    print("\nSearch finished.\n")
    return new_articles

# main entry point
def main():
    parser = argparse.ArgumentParser(prog="paper-trackr", description="Track recently published papers from PubMed, EuropePMC and bioRxiv.")
    subparsers = parser.add_subparsers(dest="command")

    add_models_parser(subparsers)
    reprocess.add_parser(subparsers)
    enrich = subparsers.add_parser("enrich", help="refresh publication metadata for saved PubMed IDs")
    enrich.add_argument("--batch-size", type=int, default=50, metavar="1..100")
    tracking = subparsers.add_parser("publications", help="check saved bioRxiv DOIs for publications")
    tracking.add_argument("--batch-size", type=int, default=20, metavar="1..100")
    subparsers.add_parser("init", help="create a new, empty library once")

    # subcommand: configure
    parser_config = subparsers.add_parser("configure", help="set up email or save summary preferences")

    mode = parser_config.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check local access without SMTP")
    mode.add_argument("--import-legacy", type=Path, help="import a private accounts.yml into the OS keyring")
    mode.add_argument("--service-credential", action="store_true", help="use a service-managed credential")

    # subcommand: manage
    parser_manage = subparsers.add_parser("manage", help="manage saved search queries")
    parser_manage.add_argument("--list", action="store_true", help="list all saved queries")
    parser_manage.add_argument("--delete", type=int, help="delete query by index (starts at 1)")
    parser_manage.add_argument("--clear", action="store_true", help="delete all queries")
    parser_manage.add_argument("--add", action="store_true", help="interactively add a new query")

    parser_manage.add_argument("--journal", choices=list(JOURNALS), action="append",
                               help="restrict a new Europe PMC query to a journal (repeatable)")

    parser.add_argument("--email-type", choices=("all", "journal", "preprint"), default="all")
    parser.add_argument("--notify-publications", action="store_true",
                        help="include previously unnotified bioRxiv publication events in email")

    # main arguments
    parser.add_argument("--dry-run", action="store_true", help="run without sending email")
    parser.add_argument("--limit", type=int, default=10, help="limit the number of requested papers")
    parser.add_argument("--days", type=int, default=3, help="search publications in the last N days")
    parser.add_argument("--save_html", action="store_true", help="save the email layout as local HTML")
    settings.add_options(parser)
    settings.add_options(parser_config)
    args = parser.parse_args()

    if args.command == "manage" and args.journal and not args.add:
        parser.error("--journal requires manage --add")
    if args.command == "configure" and settings.overrides(args):
        if args.check or args.import_legacy or args.service_credential:
            parser.error("Configure email and summaries separately.")
        settings.resolve(args, parser, save=True)
        return
    if args.command == "models":
        return handle_models(args)
    if args.command == "init":
        init_db()
        return
    if args.command in ("publications", "enrich") and not 1 <= args.batch_size <= 100:
        parser.error("--batch-size must be between 1 and 100")
    check_library()
    if args.command == "enrich":
        return enrichment.run(args.batch_size)
    if args.command == "publications":
        return publications.run(args.batch_size)
    if args.command == "summaries":
        return reprocess.handle(args, parser)

    # if running using subcomand configure
    if args.command == "configure":
        configure_email_accounts(args)
        return
    
    # if running using subcommand manage
    elif args.command == "manage":
        if not (args.list or args.delete or args.clear or args.add):
            print("No action specified. Use --add, --list, --delete N, or --clear.")
            parser_manage.print_help()
            sys.exit(0)
        else:
            handle_manage(args)
   
    options = settings.resolve(args, parser)

    # Validate configured alerts before saving any new articles.
    account = None if args.dry_run else get_email_config(optional=True)

    recipients = [r["email"] for r in account[2]] if account else []
    selection = "journal_article" if args.email_type == "journal" else args.email_type
    with newsletter.collection() as run:
        new_articles = run_search(load_search_queries(), args.limit, args.days,
                                  accept_journal=accept_journal_article, report=run)
        summarizer = SciTLDRSummarizer(options=options) if options else None
        filtered_articles = prepare_newsletter(new_articles, summarizer, recipients=recipients,
                                               selection=selection)
        run.count = len(filtered_articles)
        if args.save_html and run.previous_id is not None:
            filtered_articles = articles_since(run.previous_id)

    if run.status in ("partial", "failed"):
        raise SystemExit("Collection incomplete. Saved results retained, delivery deferred.")
    if not filtered_articles:
        print("No new papers found.")
    if args.save_html and filtered_articles:
        save_newsletter_html(filtered_articles)
    if account:
        delivery.deliver(account, selection, args.notify_publications, send_email)
    elif filtered_articles:
        reason = "dry-run" if args.dry_run else "Email alerts are off"
        print(f"{reason}. Saved {run.count} new paper(s) without sending email.")
