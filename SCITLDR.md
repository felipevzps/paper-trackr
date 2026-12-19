# SciTLDR reference runtime

The Linux x86-64 CPU setup targets WSL and Linux with Conda on PATH. It uses two explicit lock files packaged with the worker. The Conda lock pins 28 conda-forge archives, including CPython 3.7.12 and pip 24.0. The pip lock pins 22 downloads, including Fairseq 0.10.2 and PyTorch 1.13.1+cpu. Installation runs pip with hash checking, disables dependency resolution and build isolation, and checks the result with pip check. ANTLR builds locally from a pinned source archive. The resulting environment is isolated from the CLI's Python 3.11+ dependencies.

The legacy stack exists to reproduce the original decoding results. Use only trusted, verified assets. The worker is an isolated interpreter, not a security sandbox. The CPU build was tested on WSL x86-64 with Conda 25.5.1. Micromamba also supports explicit specs, but this installer uses the tested Conda path. Other architectures and GPU runtimes need separate validation.

## Model provenance

The [AllenAI project](https://github.com/allenai/scitldr) describes the BART-XSum abstract-only model. The linked Google storage object's public endpoint returned HTTP 404 during verification. The local reference checkpoint is 4,063,178,693 bytes. Its SHA-256 is `8669680be00a3114170a3cce50b86a9fd3df19f5ff432155bbb15d88a9ef0866`. This identifies the tested copy. No independent publisher checksum has been confirmed.

The dictionary and GPT-2 BPE files come from the [upstream preprocessing script](https://github.com/allenai/scitldr/blob/5ccad9c00a60ad75c9e04abf7f27d0f53f983b20/SciTLDR-Data/make_datafiles.sh). All three downloads matched the reference files byte for byte. The worker checks sizes and SHA-256 before loading the model, including when using a manually supplied directory.

The upstream repository includes an [Apache 2.0 license](https://github.com/allenai/scitldr/blob/master/LICENSE). Separate distribution terms for the externally hosted checkpoint and tokenizer have not been confirmed. Keep the assets outside the paper-trackr repository, wheels and source archives. Cite Cachola et al., *TLDR: Extreme Summarization of Scientific Documents*, when using the model in research.

## Inference-only Fairseq checkpoint

The reduced file preserves all 514 model tensors and their original precision, shares the identical embedding storage, removes training state and retains the arguments required by Fairseq. It cannot resume training. Its size is 812,760,959 bytes and its SHA-256 is `e153405e2322468f16c2f21642d53b0d63bdfd2d05bc75826f3ff3ed5939fc9d`.

`paper-trackr models install scitldr` first looks for `~/scitldr/model/scitldr_bart-xsum.tldr-ao.pt`. If absent, it downloads the reduced file from the [verified community mirror revision](https://huggingface.co/felipevzps/scitldr-bart-xsum-ao-fairseq/tree/a9ad6681ca51a167221b801ea0c519db57f91d48). An explicit `--checkpoint PATH` disables the weight download, even if the path is invalid. Use `--from-hub OWNER/MODEL` to select a public mirror explicitly. Other mirrors must provide the same file at the root of their main branch. The expected size and hash are pinned in the package independently of the mirror. A changed file fails installation before deserialization. The tokenizer still comes from the upstream Fairseq endpoints unless `--tokenizer-dir` is set. No Hub account is required for public downloads. Inference runs locally.

## Installation lifecycle

The application owns only the dedicated `models/scitldr` subdirectory of its data directory. It creates this directory exclusively. The Python environment remains at its original prefix to avoid breaking absolute paths. The installer records readiness only after a successful synthetic inference. Exceptions during setup clean up that attempt. A hard interruption may leave a directory without a readiness marker. Inspect it privately before retrying. The installer refuses to overwrite an unknown directory.

During normal inference the worker verifies the four files again, which reads about 775 MiB for the reduced checkpoint or 3.8 GiB for the original. Failures leave the article abstracts available. Use `paper-trackr models doctor` to test the selected interpreter and model independently from email delivery.

### Interrupted installation

If `models list` reports **incomplete**, first check whether an installation is still running. After it stops, inspect `models/scitldr` under the data directory (`$PAPER_TRACKR_HOME` if set, otherwise usually `~/.local/share/paper-trackr` on Linux). A missing or invalid `.ready` marker prevents activation. Never create this marker manually.

If the directory belongs to a failed installation, rename only that directory to an unused sibling name and keep it for inspection. Stop if the path is a symlink or ownership or contents are unclear. Leave the database, configuration and other directories in place. Run `paper-trackr models install scitldr` again, followed by `paper-trackr models doctor`. The installer will build a fresh environment at its final path.

### Summary preferences

Summaries start disabled. Use `paper-trackr configure --tldr` to enable them or `paper-trackr configure --no-tldr` to disable them. Configuration is independent of email and does not install the model. Settings are written atomically to a private `summaries.json` in the config directory. Invalid preferences are preserved and the newsletter falls back to abstracts unless summaries are explicitly requested.

```sh
paper-trackr configure --tldr --tldr-device cpu --tldr-batch-size 4
paper-trackr --days 1 --no-tldr
paper-trackr --days 1 --tldr --tldr-beam 2
```

Flags on a newsletter run apply only to that run. The only supported model is `scitldr`. The managed runtime uses CPU. The default `auto` device can use CUDA with a compatible external runtime. Reduce batch size if memory is limited. Set the decoder using `--tldr-beam`, `--tldr-lenpen`, `--tldr-min-len`, `--tldr-max-len`, `--tldr-retry-len` and `--tldr-no-repeat-ngram-size`. See `paper-trackr configure --help` for defaults. The minimum length must be less than the first limit, which cannot exceed the retry limit. Changing decoder settings can change the summaries.

### Reprocess saved articles offline

Use the local date the articles entered the library (`date_added`), even if their publication dates differ. These commands skip search, credentials and email delivery. Back up existing libraries first and validate changes in a separate migrated home.

```sh
# Render existing text without loading a model or changing the library.
paper-trackr summaries --date 2025-05-03 --html

# Fill missing TL;DRs and render the result.
paper-trackr summaries --date 2025-05-03 --missing --html

# Explicitly regenerate all summaries for the selected day.
paper-trackr summaries --date 2025-05-03 --regenerate
```

The preview is stored under `newsletter/paper-trackr-YYYY-MM-DD.html` in the application data directory. Repeating the export updates that dated preview. The regular newsletter file stays separate. The dated preview uses the email layout and omits matched topics. Inspect content and links before sharing it.

Both generation modes opt into local inference for the command only. They accept the same device, batch and decoding options as a newsletter run. Missing-only mode keeps existing TL;DRs and can reuse an exact cached result. Regeneration bypasses the cache and changes only records with successful results. A nonzero exit status indicates incomplete processing or an error. Successful partial results can be saved.

The SQLite library stores summary history in `summary_versions`. The cache key includes the article ID, abstract SHA-256, provider, model revision and effective options. The original checkpoint hash identifies the shared tensor revision of both validated Fairseq files. Changes to the article link, abstract or TL;DR while inference runs prevent stale writes. The new summary, its previous value and the article update are committed together. The CSV remains a record of ingestion. Include the SQLite database in your backups to preserve version history.
