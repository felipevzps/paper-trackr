from contextlib import closing
import sqlite3
import re 
import html 
import csv
from datetime import datetime 
from paper_trackr.core import schema
from paper_trackr.config.global_settings import DB_FILE, HISTORY_FILE, private_directory

def open_library():
    # SQLite's default mode creates a file on a typo or after an accidental deletion.
    return sqlite3.connect(DB_FILE.as_uri() + "?mode=rw", uri=True)


def check_library():
    if (not DB_FILE.is_file() or DB_FILE.is_symlink()
            or (DB_FILE.parent / ".incomplete").exists()
            or (DB_FILE.parent.parent / ".migration-incomplete").exists()):
        raise SystemExit("Library missing or incomplete. Check your data directory and backups.")
    private_directory(DB_FILE.parent)
    if HISTORY_FILE.is_symlink():
        raise SystemExit("Refusing a linked history file.")
    try:
        with closing(open_library()) as db:
            db.execute("SELECT id, date_added, title, author, source, publication_date, "
                       "tldr, abstract, link, keyword FROM articles LIMIT 0")
            if db.execute("SELECT 1 FROM articles LIMIT 1").fetchone():
                if not HISTORY_FILE.is_file() or HISTORY_FILE.stat().st_size == 0:
                    raise SystemExit("Missing history. Check your backup before continuing.")
            else:
                if not (DB_FILE.parent / ".initialized").is_file() or HISTORY_FILE.exists():
                    raise SystemExit("Unexpected empty library. Check your backup before continuing.")
            schema.upgrade(db, DB_FILE, HISTORY_FILE)
    except (sqlite3.Error, OSError):
        raise SystemExit("Cannot open the expected library. Check your recovery copy.") from None


def init_db():
    # Never initialize a partially migrated home, even if its database is still absent.
    if (DB_FILE.parent.parent / ".migration-incomplete").exists():
        raise SystemExit("Incomplete library. Preserve this directory and verify your backup.")
    private_directory(DB_FILE.parent.parent)
    try:
        DB_FILE.parent.mkdir(mode=0o700, exist_ok=False)
    except FileExistsError:
        raise SystemExit("Database directory exists. Refusing to initialize it again.") from None
    DB_FILE.touch(mode=0o600, exist_ok=False)
    with closing(open_library()) as c:
        c.execute('''CREATE TABLE articles (
                    id INTEGER PRIMARY KEY,
                    date_added TIMESTAMP,
                    title TEXT,
                    author TEXT,
                    source TEXT,
                    publication_date DATE,
                    tldr TEXT,
                    abstract TEXT,
                    link TEXT UNIQUE,
                    keyword TEXT
                )''')
        c.commit()
        schema.upgrade(c, DB_FILE, HISTORY_FILE, fresh=True)
    (DB_FILE.parent / ".initialized").touch(mode=0o600)


def clean_and_validate_abstract(abstract):
# decode HTML entities (e.g., &nbsp;, &amp;)
    abstract = html.unescape(abstract)

    # remove specific tags and their content (e.g., <h2>Background</h2>, <strong>Important</strong>)
    # this regex matches opening and closing pairs like <h1>...</h1>, <h2>...</h2>, <b>...</b>, <strong>...</strong>
    # e.g.:
    #   - <(h\d|b|strong)[^>]*> : match opening tag of h1-h6, b, or strong, with optional attributes
    #   - .*?                   : match any content inside the tag
    #   - </\1>                 : match the corresponding closing tag (same tag name as captured before)
    #   - flags:
    #       - IGNORECASE        : match both <H2> and <h2>, etc.
    #       - DOTALL            : allow '.' to match newlines
    abstract = re.sub(r'<(h\d|b|strong)[^>]*>.*?</\1>', '', abstract, flags=re.IGNORECASE | re.DOTALL)

    # remove all remaining HTML tags but keep their inner text
    # this regex matches any tag like <tag> or <tag attribute="...">
    abstract = re.sub(r'<[^>]+>', '', abstract)

    # normalize whitespace (replace multiple spaces, tabs, and newlines with a single space)
    abstract = re.sub(r'\s+', ' ', abstract).strip()

    # rnsure that the abstract ends properly with a sentence-ending punctuation mark (., !, ?)
    if not re.search(r'[.!?]\s*$', abstract):
        return None

    return abstract


def is_article_new(link, title):
    conn = open_library()
    c = conn.cursor()
    # verify if the paper is new
    c.execute("SELECT id FROM articles WHERE link=? OR title=?", (link, title))
    result = c.fetchone()
    conn.close()
    return result is None


def save_article(title, author, source, abstract, link, keyword, publication_date=None, tldr=None):

    # clean and validate abstract 
    clean_abstract = clean_and_validate_abstract(abstract)

    if not clean_abstract and is_article_new(link, title):
        return None 
        
    conn = open_library()
    c = conn.cursor()

    # convert list keyword to string
    keywords_str = ", ".join(keyword)

    c.execute("INSERT INTO articles (date_added, title, author, source, publication_date, tldr, abstract, link, keyword) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
              (datetime.now(), title, author, source, publication_date, tldr, clean_abstract, link, keywords_str))
        
    article_id = c.lastrowid
    conn.commit()
    conn.close()
    print('    [Saved] article')

    log_history({
        "title": title,
        "author": author, 
        "source": source,
        "publication_date": publication_date,
        "tldr": tldr,
        "abstract": clean_abstract,
        "link": link,
        "keyword": keywords_str,
    })

    return article_id


def log_history(article):
    if not HISTORY_FILE.exists():
        HISTORY_FILE.touch(mode=0o600, exist_ok=False)
    with open(HISTORY_FILE, mode="a", newline="", encoding="utf-8") as csvfile:
        fieldnames = ["date", "title", "author", "source", "publication_date", "tldr", "abstract", "link", "keyword"]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        if csvfile.tell() == 0:
            writer.writeheader()
        writer.writerow({
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "title": article["title"],
            "author": article["author"],
            "source": article.get("source", "unknown"),
            "publication_date": article.get("publication_date", ""),
            "tldr": article.get("tldr", ""),
            "abstract": article["abstract"],
            "link": article["link"],
            "keyword": article["keyword"],
        })


def save_summaries(summaries: dict[int, str]):
    """Do not replace a TL;DR saved by another process during model inference."""
    with closing(open_library()) as db, db:
        db.executemany(
            "UPDATE articles SET tldr = ? WHERE id = ? AND (tldr IS NULL OR tldr = '')",
            [(text, article_id) for article_id, text in summaries.items()],
        )


def get_articles_by_publication_date(ids, descending=True):
    conn = open_library()
    conn.row_factory = sqlite3.Row 
    c = conn.cursor()

    order = "DESC" if descending else "ASC"
    placeholders = ','.join('?' for _ in ids)
    query = f"SELECT * FROM articles WHERE id IN ({placeholders}) ORDER BY publication_date {order}"
    c.execute(query, ids)
    articles = [dict(row) for row in c.fetchall()]
    conn.close()
    return articles
