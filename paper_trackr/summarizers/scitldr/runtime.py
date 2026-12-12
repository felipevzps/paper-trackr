"""Build the reference Linux CPU environment without changing the calling interpreter."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

from .worker import ASSETS, CHECKPOINT, REDUCED, checkpoint_spec, verify_asset

DEFAULT_REPO = "felipevzps/scitldr-bart-xsum-ao-fairseq"
DEFAULT_REVISION = "a9ad6681ca51a167221b801ea0c519db57f91d48"
CONDA_LOCK = Path(__file__).with_name("conda-linux-64.lock")
PIP_LOCK = Path(__file__).with_name("pip-linux-64.lock")
TOKENIZER = "https://dl.fbaipublicfiles.com/fairseq/gpt2_bpe/"


def build_environment(prefix: Path):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise ValueError("The locked CPU environment requires Linux x86-64 or WSL x86-64.")
    conda = shutil.which("conda")
    if not conda:
        raise ValueError("Install Conda and make its executable available on PATH.")
    if prefix.exists():
        raise ValueError("A new Conda prefix is required.")

    # Conda normally records environments under the user's home. Keep that
    # registry and its download cache separate from the user's installations.
    with tempfile.TemporaryDirectory() as temp:
        env = {
            "HOME": temp, "PATH": os.environ["PATH"], "CONDA_NO_PLUGINS": "true",
            "CONDA_SOLVER": "classic", "CONDA_PKGS_DIRS": str(Path(temp) / "pkgs"),
            "CONDA_CHANNELS": "conda-forge", "PIP_CONFIG_FILE": os.devnull,
        }
        def run(args):
            subprocess.run(args, check=True, env=env, cwd=temp, timeout=1800,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        run([conda, "create", "--yes", "--quiet", "--no-default-packages",
             "--prefix", prefix, "--file", CONDA_LOCK])
        pip = [prefix / "bin/python", "-I", "-m", "pip", "--isolated",
               "--disable-pip-version-check", "--no-cache-dir"]
        run([*pip, "install", "--no-build-isolation", "--no-deps", "--require-hashes",
             "--index-url", "https://pypi.org/simple", "-r", PIP_LOCK])
        run([*pip, "check"])


def open_checkpoint(repo: str):
    # No Hub login, Git credentials or user configuration required for a public mirror.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", repo):
        raise ValueError("Use a public Hugging Face repository ID in owner/model format.")
    revision = DEFAULT_REVISION if repo == DEFAULT_REPO else "main"
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{CHECKPOINT}"
    try:
        return urlopen(url, timeout=120)
    except OSError:
        raise ValueError("Cannot download SciTLDR. Check the public repository or use --checkpoint.") from None


def stage_assets(root: Path, checkpoint: Path | None, tokenizer_dir: Path | None,
                 *, hub_repo: str | None = None):
    """Only write into a fresh private installation. Never modify source files."""
    if (checkpoint is None) == (hub_repo is None):
        raise ValueError("Select exactly one SciTLDR checkpoint source.")
    for relative, expected in ASSETS.items():
        destination = root / relative
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if destination.name == CHECKPOINT:
            if checkpoint is None:
                expected = REDUCED
                source = open_checkpoint(hub_repo)
            else:
                expected = checkpoint_spec(checkpoint)
                source = checkpoint.open("rb")
        elif tokenizer_dir is not None:
            source = (tokenizer_dir / destination.name).open("rb")
        else:
            source = urlopen(TOKENIZER + destination.name, timeout=60)
        with source, destination.open("xb") as output:
            remaining = expected[0]
            while chunk := source.read(min(remaining + 1, 1024 * 1024)):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("SciTLDR file exceeds the expected size.")
                output.write(chunk)
        verify_asset(destination, expected)
