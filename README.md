# paper-trackr
[![Demo](https://img.shields.io/badge/demo-click%20here-orange.svg)](https://felipevzps.github.io/newsletter/)
[![PyPI version](https://img.shields.io/pypi/v/paper-trackr)](https://pypi.org/project/paper-trackr/)
[![Status](https://img.shields.io/badge/status-active-success.svg)]()
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/felipevzps/paper-trackr/blob/main/LICENSE)

Tired of missing out on cool papers? `paper-trackr` keeps an eye on **PubMed**, **EuropePMC**, and **bioRxiv** for you, scanning recent papers and sending to you via email. Just set your keywords and authors, and let it do the digging!

---

# features

- Tracks new papers across [PubMed](https://pubmed.ncbi.nlm.nih.gov/), [EuropePMC](https://europepmc.org/), and [bioRxiv](https://www.biorxiv.org/)
- Custom filters for keywords and authors
- Send email alerts `(optional)`
- Easy to use and automate

---

# quick usage

Use Python 3.11 or newer in a virtual environment.

```bash
# install paper-trackr
$ python -m pip install paper-trackr

# create a library once, then add your first query
$ paper-trackr init
$ paper-trackr manage --add

# find and save new papers from the last 3 days
$ paper-trackr --days 3
```

Email alerts are off until you configure them. Add `--save_html` to save the newsletter locally.

On Linux and WSL, the default folders are `~/.local/share/paper-trackr/` for data, `~/.config/paper-trackr/` for settings and `~/.cache/paper-trackr/` for cache.

---

# SciTLDR summaries (optional)

Add a one-sentence TL;DR above each abstract with [SciTLDR](https://github.com/allenai/scitldr), developed by researchers at AllenAI. On Linux or WSL (x86-64), install Conda and allow at least 6 GiB of free disk space.

```bash
# install and check the model
$ paper-trackr models install scitldr
$ paper-trackr models doctor scitldr

# enable summaries for future runs
$ paper-trackr configure --tldr
```

For a single run, use `paper-trackr --days 1 --tldr` to include summaries or `--no-tldr` to skip them.

---

# managing queries

You can create multiple queries using `manage --add`:
```bash
# interactively add a new search query
$ paper-trackr manage --add

# example: creating a query to search for bioinformatics + genomics related papers in bioRxiv
Would you like to create a new search query? (y/N): y
Enter keywords (comma-separated, or leave empty): bioinformatics, genomics
Enter authors (comma-separated, or leave empty):
Enter sources (bioRxiv, PubMed, EuropePMC — comma-separated, or leave empty for all): bioRxiv
Search query saved.
```
>[!NOTE]
>To follow researchers or groups, enter their names in the authors field.

You can check your queries using `manage --list`
```bash
# list all saved queries
$ paper-trackr manage --list

Saved queries:
  [1] keywords: bioinformatics, genomics | authors: none | sources: bioRxiv
```

You can also delete queries using `manage --delete N`:
```bash
# delete the 1st query
$ paper-trackr manage --delete 1
Query #1 removed.
```

Or delete all queries using `manage --clear`
```bash
# clear all saved queries (asks for confirmation)
$ paper-trackr manage --clear

Are you sure you want to delete all saved queries? (y/N): y
All queries deleted.
```

---

# email alerts (optional)

To enable alerts, run `paper-trackr configure`. The example shows the addresses for clarity. The prompts hide your input.

```console
$ paper-trackr configure
? Sender email (hidden): sender@example.com
? Recipient emails, comma-separated (hidden): reader@example.com, colleague@example.org
? Google App Password: ****************
Email configuration verified and saved.
```

> [!IMPORTANT]
> Use a [Google App Password](https://support.google.com/accounts/answer/185833) instead of your regular Gmail password.

Run `paper-trackr configure --check` to check local access without sending an email.

Once configured, each run emails new papers. Use `--dry-run` to skip email for one run. It still saves new papers, so they won't be emailed on the next run.

[See the latest newsletter](https://felipevzps.github.io/newsletter/).

---

# automating daily paper tracking (optional)

To check for new papers every day at 5 AM, run `crontab -e` and add this line using the full path to your executable.

```cron
0 5 * * * /path/to/venv/bin/paper-trackr --days 1
```

If you enable alerts, make sure the scheduled job can read your email credentials.

---

# contact

For questions, feel free to open an [issue](https://github.com/felipevzps/paper-trackr/issues).

---

# license

[MIT](https://github.com/felipevzps/paper-trackr/blob/main/LICENSE)
