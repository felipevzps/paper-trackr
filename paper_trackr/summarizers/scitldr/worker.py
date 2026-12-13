"""Run the paper-trackr #15 decoder in the separate SciTLDR environment.

paper-trackr invokes this script with SCITLDR_PYTHON (tested with
Python 3.7, fairseq 0.10.2 and torch 1.13.1). SCITLDR_DIR defaults to the
allenai/scitldr checkout at ~/scitldr. Keep the BART-XSum AO checkpoint in
model/ and the original dictionary and GPT-2 BPE files in SciTLDR-Data/.
JSON requests carry only an article ID and abstract. Responses carry the ID and text.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import re
from tempfile import TemporaryDirectory

# Keep this module usable directly under isolated Python 3.7 (-I).
CHECKPOINT = "scitldr_bart-xsum.tldr-ao.pt"
REDUCED = (812760959, "e153405e2322468f16c2f21642d53b0d63bdfd2d05bc75826f3ff3ed5939fc9d")
ASSETS = {
    "model/" + CHECKPOINT: (4063178693, "8669680be00a3114170a3cce50b86a9fd3df19f5ff432155bbb15d88a9ef0866"),
    "SciTLDR-Data/dict.txt": (603290, "2c31c5b236661067fe8626775eb995ef5fe808ac87d2ad4a6ddbef68550f5cc6"),
    "SciTLDR-Data/encoder.json": (1042301, "196139668be63f3b5d6574427317ae82f612a97c5d1cdaf36ed2256dbf636783"),
    "SciTLDR-Data/vocab.bpe": (456318, "1ce1664773c50f3e0cc8842619a93edc4624525b728b188a9e0be33b7726adc5"),
}


def verify_asset(path, expected):
    size, sha256 = expected
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError("Incorrect SciTLDR file size")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        raise ValueError("Incorrect SciTLDR checksum")


def checkpoint_spec(path):
    if path.is_file():
        for spec in (REDUCED, ASSETS["model/" + CHECKPOINT]):
            if path.stat().st_size == spec[0]:
                return spec
    raise ValueError("Expected a verified original or inference-only SciTLDR checkpoint.")


def verify_assets(root):
    for relative, expected in ASSETS.items():
        if relative == "model/" + CHECKPOINT:
            expected = checkpoint_spec(root / relative)
        verify_asset(root / relative, expected)


# Decoder settings from paper-trackr PR #15.
DEFAULTS = dict(model="scitldr", device="auto", batch_size=32, beam=2, lenpen=1.0,
                min_len=10, max_len=60, retry_len=96, no_repeat_ngram_size=3)


def validate(options):
    if not isinstance(options, dict) or options.keys() - DEFAULTS.keys():
        raise ValueError("Unknown summary setting")
    config = dict(DEFAULTS, **options)
    if config["model"] != "scitldr" or config["device"] not in ("auto", "cpu", "cuda"):
        raise ValueError("Unsupported SciTLDR model or device")
    for key, lower, upper in (("batch_size", 1, 32), ("beam", 1, 16), ("min_len", 1, 255),
                              ("max_len", 2, 256), ("retry_len", 2, 256),
                              ("no_repeat_ngram_size", 0, 16), ("lenpen", 0.0, 5.0)):
        value = config[key]
        allowed = (int, float) if key == "lenpen" else (int,)
        if type(value) not in allowed or not lower <= value <= upper:
            raise ValueError(f"SciTLDR {key} must be between {lower} and {upper}")
    if not config["min_len"] < config["max_len"] <= config["retry_len"]:
        raise ValueError("SciTLDR requires min_len < max_len <= retry_len")
    return config


def complete(text):
    return bool(re.search(r"""[.!?]["')\]”’]*$""", text.strip()))


def decode(bart, abstracts, options=DEFAULTS):
    def sample(inputs, limit):
        results = bart.sample(inputs, beam=options["beam"], lenpen=options["lenpen"],
                              max_len_b=limit, min_len=options["min_len"],
                              no_repeat_ngram_size=options["no_repeat_ngram_size"])
        if len(results) != len(inputs):
            raise ValueError("SciTLDR returned an unexpected number of summaries")
        return [text.strip() for text in results]

    summaries = sample(abstracts, options["max_len"])
    retry = [i for i, text in enumerate(summaries) if not complete(text)]
    if retry:
        try:
            replacements = sample([abstracts[i] for i in retry], options["retry_len"])
        except (RuntimeError, ValueError):
            replacements = [""] * len(retry)
        for i, text in zip(retry, replacements):
            summaries[i] = text if complete(text) else ""
    return summaries


def summarize(requests, options=DEFAULTS):
    import torch
    from fairseq.models.bart import BARTModel

    root = Path(os.environ.get("SCITLDR_DIR", "~/scitldr")).expanduser().resolve()
    verify_assets(root)
    data = root / "SciTLDR-Data"
    # BART.sample encodes raw text itself. Fairseq needs only the two dictionaries.
    with TemporaryDirectory() as directory:
        for lang in ("source", "target"):
            (Path(directory) / f"dict.{lang}.txt").symlink_to(data / "dict.txt")
        bart = BARTModel.from_pretrained(
            str(root / "model"),
            checkpoint_file=CHECKPOINT,
            data_name_or_path=directory,
            task="translation",
            source_lang="source",
            target_lang="target",
            gpt2_encoder_json=str(data / "encoder.json"),
            gpt2_vocab_bpe=str(data / "vocab.bpe"),
        )
    if options["device"] == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    if options["device"] != "cpu" and torch.cuda.is_available():
        bart.cuda().half()
    bart.eval()
    with torch.no_grad():
        return decode_requests(bart, requests, options)


def decode_requests(bart, requests, options=DEFAULTS):
    size = options["batch_size"]
    results = []
    for start in range(0, len(requests), size):
        batch = requests[start:start + size]
        try:
            texts = decode(bart, [item["abstract"] for item in batch], options)
        except (RuntimeError, ValueError):
            # An invalid batch must not shift IDs or discard earlier batches.
            continue
        for item, text in zip(batch, texts):
            if text:
                results.append({"id": item["id"], "text": text})
    return results


if __name__ == "__main__":
    settings = validate(json.loads(sys.argv[1])) if len(sys.argv) > 1 else DEFAULTS
    json.dump(summarize(json.load(sys.stdin), settings), sys.stdout)
