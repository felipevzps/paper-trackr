"""Run the legacy model in its own interpreter. No ML dependencies in the CLI."""
from collections.abc import Mapping
import json
import os
from pathlib import Path
import subprocess
import sys

from paper_trackr.config.global_settings import DATA_DIR
from .worker import ASSETS, CHECKPOINT, validate

MANAGED = DATA_DIR / "models/scitldr"
READY = b"paper-trackr-scitldr-v1\n"
WORKER = Path(__file__).with_name("worker.py")
WORKER_ENV = ("HOME", "PATH", "LANG", "LC_ALL", "SCITLDR_DIR", "CUDA_VISIBLE_DEVICES",
              "OMP_NUM_THREADS", "MKL_NUM_THREADS", "SYSTEMROOT", "TEMP", "TMP")


def managed_ready():
    marker = MANAGED / ".ready"
    try:
        return (not MANAGED.is_symlink() and not marker.is_symlink() and marker.is_file()
                and marker.stat().st_size == len(READY) and marker.read_bytes() == READY)
    except OSError:
        return False


def resolve_runtime():
    if not {"SCITLDR_DIR", "SCITLDR_PYTHON"}.intersection(os.environ) and managed_ready():
        return MANAGED / "env/bin/python", MANAGED
    python = Path(os.environ.get("SCITLDR_PYTHON", "~/miniconda3/envs/scitldr/bin/python"))
    root = Path(os.environ.get("SCITLDR_DIR", "~/scitldr"))
    return python.expanduser(), root.expanduser()


class SciTLDRSummarizer:
    def __init__(self, runtime=None, *, options=None):
        self.options = validate({} if options is None else options)
        self.runtime = runtime

    @property
    def cache_identity(self):
        # The pinned full and inference-only files have identical model tensors.
        revision = ASSETS["model/" + CHECKPOINT][1]
        return ("scitldr-fairseq", revision, json.dumps(self.options, sort_keys=True))

    def summarize(self, abstracts: Mapping[int, str]) -> dict[int, str]:
        if not abstracts:
            return {}
        inputs = [{"id": key, "abstract": text} for key, text in abstracts.items()]
        try:
            python, root = self.runtime or resolve_runtime()
            env = {name: os.environ[name] for name in WORKER_ENV if name in os.environ}
            env["SCITLDR_DIR"] = str(root)
            result = subprocess.run(
                [python, "-I", WORKER, json.dumps(self.options)], input=json.dumps(inputs),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                encoding="utf-8", check=True, timeout=1800,
                env=env,
            )
            rows = json.loads(result.stdout)
            if not isinstance(rows, list):
                raise ValueError("Invalid SciTLDR response")
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            print(f"SciTLDR unavailable. Keeping abstracts. {type(error).__name__}", file=sys.stderr)
            return {}

        summaries = {}
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = row.get("id")
            if type(key) is not int or key not in abstracts:
                continue
            if key in seen:
                # Conflicting results cannot be resolved safely.
                summaries.pop(key, None)
                continue
            seen.add(key)
            text = row.get("text")
            if isinstance(text, str) and text.strip():
                summaries[key] = text.strip()
        if len(summaries) != len(inputs):
            print(f"SciTLDR returned {len(summaries)} of {len(inputs)} summaries.", file=sys.stderr)
        return summaries
