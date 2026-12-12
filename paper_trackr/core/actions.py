import argparse
import sys
from pathlib import Path
from paper_trackr.core import reprocess
from paper_trackr.core.db_utils import init_db, check_library, accept_journal_article
from paper_trackr.core.biorxiv_request import search_biorxiv
from paper_trackr.core.pubmed_request import search_pubmed
from paper_trackr.core.epmc_request import JOURNALS, search_epmc, search_journal
from paper_trackr.core.mailer import send_email, save_newsletter_html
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
def run_search(search_queries, limit, days, *, accept_journal=None):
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
                new_articles.extend(search_journal(journal, keywords, authors, days, limit,
                                                   accept=accept_journal))
            continue

        if "bioRxiv" in sources:
            print("    Searching bioRxiv...")
            new_articles.extend(search_biorxiv(keywords, authors)[:limit])

        if "PubMed" in sources:
            print("    Searching PubMed...")
            new_articles.extend(search_pubmed(keywords, authors, days)[:limit])

        if "EuropePMC" in sources:
            print("    Searching EuropePMC...")
            new_articles.extend(search_epmc(keywords, authors, days)[:limit])
    
    print("\nSearch finished.\n")
    return new_articles

# main entry point
def main():
    parser = argparse.ArgumentParser(prog="paper-trackr", description="Track recently published papers from PubMed, EuropePMC and bioRxiv.")
    subparsers = parser.add_subparsers(dest="command")

    add_models_parser(subparsers)
    reprocess.add_parser(subparsers)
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

    # main arguments
    parser.add_argument("--dry-run", action="store_true", help="run without sending email")
    parser.add_argument("--limit", type=int, default=10, help="limit the number of requested papers")
    parser.add_argument("--days", type=int, default=3, help="search publications in the last N days")
    parser.add_argument("--save_html", action="store_true", help="save html page before sending email")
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
    check_library()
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

    # get email configuration if not running with dry-run
    if not args.dry_run:
        sender_email, password, receivers = get_email_config()

    search_queries = load_search_queries()
    new_articles = run_search(search_queries, args.limit, args.days, accept_journal=accept_journal_article)
    summarizer = SciTLDRSummarizer(options=options) if options else None
    filtered_articles = prepare_newsletter(new_articles, summarizer)

    # send email if found new papers
    if not args.dry_run and filtered_articles:
        print(f"\nSending {len(filtered_articles)} new paper(s) via email...")
        for receiver in receivers:
            send_email(filtered_articles, sender_email, receiver["email"], password)
        print("Emails sent successfully!\n")
    
    # --save_html: save html if found new papers
    if args.save_html and filtered_articles:
        save_newsletter_html(filtered_articles)

    # print message if dont found new papers
    elif not args.dry_run and not filtered_articles:
        print("No new paper(s) found - no emails were sent.\n")
    
    # --dry-run: print message if user is running with dry-run
    elif args.dry_run:
        if filtered_articles:
            print(f"\ndry-run: {len(filtered_articles)} new paper(s) would have been sent.\n")
        else:
            print("dry-run: no new paper(s) found - nothing would have been sent.\n")
