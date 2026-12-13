# Changelog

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
