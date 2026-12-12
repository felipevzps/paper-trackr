"""Opt-in CPU model management. Never install into a caller's existing environment."""
from pathlib import Path
import shutil
import subprocess

from paper_trackr.config.global_settings import private_directory, write_private
from .backend import SciTLDRSummarizer, MANAGED, READY, managed_ready, resolve_runtime
from .runtime import DEFAULT_REPO, build_environment, stage_assets
from .worker import ASSETS, CHECKPOINT

SAMPLE = ("We evaluate a method for indexing scientific documents. "
          "Combining keyword search with a document index improves retrieval accuracy "
          "over keyword search alone on a synthetic corpus.")


def add_models_parser(commands):
    models = commands.add_parser("models", help="manage optional local summarizers")
    tasks = models.add_subparsers(dest="task", required=True)
    tasks.add_parser("list")
    install = tasks.add_parser("install")
    install.add_argument("name", choices=["scitldr"])
    source = install.add_mutually_exclusive_group()
    source.add_argument("--checkpoint", type=Path, help="original or reduced SciTLDR BART-XSum AO file")
    source.add_argument("--from-hub", metavar="OWNER/MODEL",
                        help=f"override the public mirror (default if no local checkpoint: {DEFAULT_REPO})")
    install.add_argument("--tokenizer-dir", type=Path, help="use existing Fairseq BPE files")
    tasks.add_parser("doctor").add_argument("name", nargs="?", default="scitldr", choices=["scitldr"])
    tasks.add_parser("remove").add_argument("name", choices=["scitldr"])


def smoke_test(python, root):
    if not python.is_file():
        raise ValueError("SciTLDR interpreter missing. Check SCITLDR_PYTHON or install the model.")
    result = SciTLDRSummarizer((python, root)).summarize({1: SAMPLE})
    if not result.get(1):
        raise ValueError("SciTLDR inference failed. Check interpreter, asset hashes and available memory.")


RECOVERY = (
    "Incomplete or unmanaged SciTLDR installation. Check that no installer is running. "
    "Inspect models/scitldr in the application data directory. Preserve it under a new "
    "name only after confirming its contents. Never follow symlinks or delete unknown files. "
    "Then run paper-trackr models install scitldr and paper-trackr models doctor. See SCITLDR.md."
)


def incomplete():
    return (MANAGED.exists() or MANAGED.is_symlink()) and not managed_ready()


def install(checkpoint, tokenizer_dir, hub_repo=None):
    if MANAGED.exists() or MANAGED.is_symlink():
        if managed_ready():
            print("SciTLDR is already installed. Run paper-trackr models doctor to verify it.")
            return
        raise ValueError(RECOVERY)
    if checkpoint is not None and not checkpoint.is_file():
        raise ValueError("Supply --checkpoint PATH or --from-hub OWNER/MODEL. See SCITLDR.md.")
    private_directory(MANAGED.parent)
    MANAGED.mkdir(mode=0o700)
    try:
        print("Checking SciTLDR assets...", flush=True)
        stage_assets(MANAGED, checkpoint, tokenizer_dir, hub_repo=hub_repo)
        print("Building the isolated CPU environment...", flush=True)
        build_environment(MANAGED / "env")
        print("Testing SciTLDR inference...", flush=True)
        smoke_test(MANAGED / "env/bin/python", MANAGED)
        write_private(MANAGED / ".ready", READY.decode("ascii"))
    except BaseException:
        # This invocation exclusively created MANAGED. No external inputs are removed.
        shutil.rmtree(MANAGED)
        raise
    print("SciTLDR installed and verified.")


def remove():
    if not managed_ready():
        raise ValueError("No managed installation found. External installations are never removed.")
    if MANAGED.parent.is_symlink() or MANAGED.resolve() != MANAGED.absolute():
        raise ValueError("Refusing removal through a linked directory.")
    allowed = {"env", ".ready", "model", "SciTLDR-Data"}
    if any(item.name not in allowed or item.is_symlink() for item in MANAGED.iterdir()):
        raise ValueError("Unexpected files in the installation. Refusing removal.")
    for directory in ("model", "SciTLDR-Data"):
        for item in (MANAGED / directory).glob("*"):
            if str(item.relative_to(MANAGED)) not in ASSETS or not item.is_file() or item.is_symlink():
                raise ValueError("Unexpected model assets. Refusing removal.")
    shutil.rmtree(MANAGED)
    print("Managed SciTLDR removed.")


def handle_models(args):
    try:
        if incomplete():
            if args.task == "list":
                print("scitldr     incomplete")
                print(RECOVERY)
                return
            raise ValueError(RECOVERY)
        if args.task == "install":
            source = args.checkpoint.expanduser() if args.checkpoint is not None else None
            repo = args.from_hub
            if source is None and repo is None:
                local = Path.home() / "scitldr/model" / CHECKPOINT
                if local.is_file():
                    source = local
                else:
                    repo = DEFAULT_REPO
            install(source, args.tokenizer_dir, repo)
            if resolve_runtime()[1] != MANAGED:
                print("SCITLDR_DIR or SCITLDR_PYTHON selects an external installation.")
        elif args.task == "remove":
            remove()
        elif args.task == "list":
            python, root = resolve_runtime()
            status = "managed" if managed_ready() else "not installed"
            print(f"scitldr     {status}")
            if root != MANAGED and python.is_file():
                print("An external interpreter is selected. Run models doctor to verify.")
        else:
            smoke_test(*resolve_runtime())
            print("SciTLDR assets and local inference verified.")
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"SciTLDR operation failed ({type(error).__name__}). Check storage and network.") from None
