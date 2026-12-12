# paper-trackr
[![Demo](https://img.shields.io/badge/demo-click%20here-orange.svg)](https://felipevzps.github.io/newsletter/newsletter.html)
[![PyPI version](https://img.shields.io/pypi/v/paper-trackr)](https://pypi.org/project/paper-trackr/)
[![Status](https://img.shields.io/badge/status-active-success.svg)]()
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Tired of missing out on cool papers? `paper-trackr` keeps an eye on **PubMed**, **EuropePMC**, and **bioRxiv** for you, scanning recent papers and sending to you via email. Just set your keywords and authors, and let it do the digging!

---

# features

- Tracks new papers across [PubMed](https://pubmed.ncbi.nlm.nih.gov/), [EuropePMC](https://europepmc.org/), and [bioRxiv](https://www.biorxiv.org/)
- Custom filters for keywords and authors
- Send email alerts `(optional)`
- Easy to use and automate

---

## Quick start

From this checkout, use Python 3.11 or newer in a virtual environment.

```bash
# from the checkout on Linux or WSL, using a new environment path
$ python3.11 -m venv ~/.venvs/paper-trackr
$ source ~/.venvs/paper-trackr/bin/activate
$ python -m pip install .

# first-time setup only
$ paper-trackr init

# create your first query (e.g., bioinformatics papers in bioRxiv)
$ paper-trackr manage --add

# search for papers published in the last 3 days (dry-run = don't send email)
$ paper-trackr --dry-run --days 3

# (optional) configure sender/receiver emails for alerts
$ paper-trackr configure

# send papers published in the last 3 days by email
$ paper-trackr --days 3
```

---

## User storage

Run `paper-trackr init` once for a new library. Package updates leave user data outside the Python environment. When a database schema change is required, the application backs up the SQLite database and CSV history in the data directory under `backups/` before applying the change in a transaction. Keep independent copies of important data.

By default, platformdirs selects per-user data, configuration and cache locations. On Linux with default XDG settings, these are `~/.local/share/paper-trackr`, `~/.config/paper-trackr` and `~/.cache/paper-trackr`. Set `PAPER_TRACKR_HOME` to an absolute private directory to group the database, config, cache and newsletter under one root. Use the same setting for scheduled jobs. The HTML output is `newsletter/paper-trackr_newsletter.html` under the data directory.

## Optional SciTLDR summaries

On Linux x86-64 or WSL x86-64 with Conda on PATH, run the following commands to install and verify the optional local summarizer. A fresh installation downloads the [813 MB Fairseq checkpoint](https://huggingface.co/felipevzps/scitldr-bart-xsum-ao-fairseq) without a Hugging Face account. See [SciTLDR setup](SCITLDR.md) for the pinned revision and checksums.

```sh
paper-trackr models install scitldr
paper-trackr models doctor scitldr
```

Use `paper-trackr configure --tldr` to save a preference, or add `--tldr` to a single newsletter run. Use `--no-tldr` to skip summaries for one run. See [summary preferences](SCITLDR.md#summary-preferences).

```sh
paper-trackr --days 1 --tldr --save_html
```

The installer copies the weights into the user data directory, downloads and verifies the three Fairseq tokenizer files, builds the isolated CPU environment and runs a local inference check. Allow at least 6 GiB of free disk space for the additional copy, runtime and temporary files. Model commands work before library initialization. For an existing installation, back up your library before upgrading. Use `--dry-run` to skip email delivery during a newsletter run. It still saves new articles.

- The installer reuses `~/scitldr/model/scitldr_bart-xsum.tldr-ao.pt` if present. Override the source with `--checkpoint PATH` for an original or reduced local file, or `--from-hub OWNER/MODEL` for a public mirror of the same reduced weights. Supply `--tokenizer-dir /path/to/SciTLDR-Data` to use local copies of dict.txt, encoder.json and vocab.bpe.
- `paper-trackr models doctor` verifies the selected installation through a synthetic abstract. It does not read the article database or email configuration.
- `paper-trackr models remove scitldr` deletes the dedicated managed directory. Keep personal files out of that directory. Your original checkpoint, external Conda environments and library are separate.
- An existing manual installation still works. Explicit `SCITLDR_PYTHON` or `SCITLDR_DIR` selects manual mode. The defaults in manual mode are `~/miniconda3/envs/scitldr/bin/python` and `~/scitldr`. Without overrides, a verified managed installation takes priority.

Revisit saved articles without a search or email using `paper-trackr summaries --date 2025-05-03 --html`. See [offline reprocessing](SCITLDR.md#reprocess-saved-articles-offline) for missing summaries, regeneration and version history.

The first pass uses the decoder settings from PR #15. Summaries without terminal punctuation get one retry with a 96-token limit instead of 60. If a summary still looks incomplete or inference fails, the newsletter keeps the abstract.

### Adding a summarizer

Implement `paper_trackr.summarizers.Summarizer` and pass it to `prepare_newsletter` in `core/pipeline.py`. The provider receives a mapping of article IDs to abstracts and returns a mapping of IDs to successful summaries. Omit failed articles. The pipeline filters unknown IDs, preserves existing summaries and reads back persisted rows for both delivery formats.

The SciTLDR backend launches `summarizers/scitldr/worker.py` with the isolated interpreter. Only article IDs and abstracts cross the JSON input boundary. The worker can return results out of order. The backend ignores malformed entries and rejects duplicate IDs. Torch and Fairseq stay in the worker.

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
>You can also create queries for your favorite researcher / groups!  
>Just include their names in the author sessions.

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

# Email alerts on the development branch

For a fresh install from this checkout with native credential storage, install the email extra in a separate environment.

```sh
python -m pip install '.[email]'
# Only for a brand-new library
paper-trackr init
paper-trackr configure
paper-trackr configure --check
```

Enter the sender, comma-separated recipients and a [Google app password](https://support.google.com/accounts/answer/185833) at the hidden prompts. Never enter a password as a command argument. The app stores the account record under a random identifier in Secret Service on Linux, Keychain on macOS or Credential Manager on Windows. The new private accounts.yml holds a provider name and an opaque identifier. Unsupported or inaccessible stores stop setup. There is no plaintext fallback.

The local check reads and validates the stored record. It does not contact Google, test SMTP authentication, run a search or send mail. Run it in the same context as the scheduler before any switch. Protect the keyring and keep the previous configuration available until recovery has been verified. Reconfiguration leaves the previous keyring entry available for rollback.

## Unattended service credentials

If the service has no unlocked native store, an administrator can provision an encrypted service credential named `paper-trackr-email` via [systemd credentials](https://systemd.io/CREDENTIALS/). Supply a YAML record with sender.email, sender.password and a receiver list containing email fields through the service manager. The program reads only the private runtime credential under `CREDENTIALS_DIRECTORY`. The file must be owned by the service user and inaccessible to other users. The environment variable holds a directory path only.

Run `paper-trackr configure --service-credential` once inside the provisioned service context, then run `paper-trackr configure --check` there. Availability depends on the host. A regular cron job without an accessible credential provider requires separate provisioning. Do not store secrets in cron entries, shell scripts or version control.

---

# automating daily paper tracking (optional)

To get the most out of `paper-trackr`, you can automate its execution on a daily basis.  
By creating a simple bash script and scheduling it with [cron](https://en.wikipedia.org/wiki/Cron), you’ll receive fresh paper updates every day!  

Example script: `run-paper-trackr.sh`

```bash
# create a script to run paper-trackr
$ mkdir paper-trackr-logs && cd paper-trackr-logs 
$ vi run-paper-trackr.sh

# content of the script:
#!/bin/bash

# run paper-trackr (default days is 3)
paper-trackr --days 1

# make sure your script is executable:
$ chmod +x run-paper-trackr.sh
```

Now, you just have to schedule it with a `cron table file`:
```bash
# open your cron table file
$ crontab -e

# add a line like this to run the script every day at 5 AM:
0 5 * * * /path/to/paper-trackr-logs/run-paper-trackr.sh >> /path/to/paper-trackr-logs/logs/cron.log 2>&1
```

This ensures that `paper-trackr` will check for new papers every morning and email you if configured!

---

# contact 

For questions, feel free to open an [issue](https://github.com/felipevzps/paper-trackr/issues).

---

# license

```
MIT License

Copyright (c) 2025 Felipe Vaz Peres

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Journal filters

Add a search for one or more journals indexed by [Europe PMC](https://europepmc.org/RestfulWebService). Enter optional keywords and authors at the prompts. Repeat `--journal` to include multiple titles.

```sh
paper-trackr manage --add --journal Nature --journal "Nature Communications" --journal "Nature Methods"
```

The filter matches the journal ISSN and checks both first publication and first indexing in Europe PMC within the requested window. It also checks [Europe PMC updates](https://dev.europepmc.org/doc/EBI_Europe_PMC_Web_Service_Reference.pdf#page=61) in that window for papers first indexed in the last 30 days. This can pick up abstracts added later. Saved articles and their summaries are never replaced by this search. An older paper indexed today can appear with its original publication date. Articles already in the library do not count toward the per-journal limit. Each search checks up to five pages per journal. Coverage depends on indexing and abstract availability. Results without abstracts are skipped. Searches without journal filters keep their original sources. The journal and retrieval provider appear together in the newsletter. Check the publisher's reuse terms before redistributing abstracts.

## Newsletter formats

Each email includes plain text and a light HTML layout. The publication date appears beside the journal or source, above the title, authors and color-coded research areas. Each area has a consistent pastel color derived from its name. An optional SciTLDR summary precedes the full abstract and paper link.

The separate `--save_html` export includes each article's matched keywords so the website can build topic filters. Publishing this HTML makes those keywords visible to readers. Email styling is independent of the website export.
