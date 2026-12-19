# Changelog

## 1.2.0

### Publications and alerts

- Distinguish journal articles from preprints using source metadata. A journal label alone does not establish peer review.
- Run `paper-trackr publications` to match saved bioRxiv preprints to journal publications. Use `paper-trackr enrich` to fill gaps in saved PubMed metadata. Both commands contact the respective services only when requested.
- Filter new alerts with `--email-type all`, `journal` or `preprint`. Use `--notify-publications` to include publication events. The first notification can include historical matches.
- Defer email after incomplete searches and retry pending deliveries per recipient. Check ambiguous submissions before resending.

### Upgrading

- The first library upgrade backs up existing data before migrating to SQLite schema 7. Keep the backup for rollback.
- **HTML format change.** `--save_html` now uses the email layout. Update any scripts that parse the previous template. Static sites can use the read-only SQLite views documented in the README.
- Remove unused SciTLDR scripts and database placeholders. Existing user libraries and installed models remain outside the package.

## 1.1.0

### Getting started

- Use Python 3.11 or newer. Run `paper-trackr init` once to create a new library.
- Searches work without an email account. Run `paper-trackr configure` to opt in to email alerts.
- Libraries, settings and downloaded models live outside the installed package. Database schema upgrades back up the library and CSV history before applying changes.

### Finding and reading papers

- Filter Europe PMC searches by journal and find papers indexed after publication.
- Match papers across sources using DOIs and normalized repository links.
- Read newsletters in HTML or plain text. Website exports retain keyword filters.
- Generate optional local summaries and revisit saved papers by date.

### SciTLDR

[AllenAI's SciTLDR researchers](https://github.com/allenai/scitldr) developed the summarization model. The optional installer uses their BART-XSum abstract-only model with Fairseq. The community checkpoint removes training state for inference. Model weights are downloaded separately.
