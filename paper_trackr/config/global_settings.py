"""Keep all mutable state outside the installed Python package."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from platformdirs import PlatformDirs

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_FILE = BASE_DIR / "templates" / "newsletter_template.html"

if "PAPER_TRACKR_HOME" in os.environ:
    DATA_DIR = Path(os.environ["PAPER_TRACKR_HOME"]).expanduser()
    if not DATA_DIR.is_absolute():
        raise SystemExit("PAPER_TRACKR_HOME must be an absolute path.")
    CONFIG_DIR = DATA_DIR / "config"
    CACHE_DIR = DATA_DIR / "cache"
else:
    dirs = PlatformDirs("paper-trackr", appauthor=False)
    CONFIG_DIR = dirs.user_config_path
    DATA_DIR = dirs.user_data_path
    CACHE_DIR = dirs.user_cache_path

ACCOUNTS_FILE = CONFIG_DIR / "accounts.yml"
SEARCH_QUERIES_FILE = CONFIG_DIR / "search_queries.yml"
DATABASE_DIR = DATA_DIR / "database"
DB_FILE = DATABASE_DIR / "articles.db"
HISTORY_FILE = DATABASE_DIR / "history.csv"
NEWSLETTER_OUTPUT = DATA_DIR / "newsletter" / "paper-trackr_newsletter.html"


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or (os.name == "posix" and (
            path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077)):
        raise SystemExit("Expected a private directory owned by the current user.")


def write_private(path, text):
    """Replace a complete file atomically. Never truncate the previous version on error."""
    private_directory(path.parent)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
