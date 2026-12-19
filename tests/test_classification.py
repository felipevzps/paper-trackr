import sqlite3
import unittest
import xml.etree.ElementTree as ET
from contextlib import closing

from paper_trackr.core import classification, schema
from paper_trackr.core.epmc_request import parse_epmc_results
from paper_trackr.core.pubmed_request import parse_pubmed_results


class ClassificationTests(unittest.TestCase):
    def test_historical_import_keeps_values_and_precision(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE articles(id INTEGER PRIMARY KEY, source TEXT, publication_date DATE)")
            db.executemany("INSERT INTO articles VALUES (?,?,?)", [
                (1, "PPR", "2026-6-30"), (2, "bioRxiv", "2026-06"),
                (3, "MED", "2026"), (4, "PubMed", "2025-02-30")])
            before = schema.fingerprint(db)
            classification.backfill(db)
            classification.backfill(db)
            self.assertEqual(schema.fingerprint(db), before)
            self.assertEqual(db.execute("""SELECT publication_type, published_at, date_precision
                FROM article_classification ORDER BY article_id""").fetchall(), [
                ("preprint", "2026-06-30", "day"), ("preprint", "2026-06", "month"),
                ("unknown", "2026", "year"), ("unknown", None, None)])

    def test_pubmed_preprint_overrides_generic_label(self):
        root = ET.fromstring("""<Set><PubmedArticle><MedlineCitation><Article>
            <ArticleDate><Year>2026</Year></ArticleDate>
            <PublicationTypeList><PublicationType>Journal Article</PublicationType>
            <PublicationType>Preprint</PublicationType></PublicationTypeList>
            </Article></MedlineCitation></PubmedArticle></Set>""")
        article, = parse_pubmed_results(root, [])
        self.assertEqual(classification.classify(article["source"], article["publication_types"]),
                         ("preprint", "unverified", "Preprint"))

    def test_europe_pmc_types(self):
        for labels, expected in [(["Journal Article"], "journal_article"),
                                 (["journal article", "Editorial"], "other"),
                                 (["Conference Proceedings"], "other"),
                                 ([], "unknown")]:
            article, = parse_epmc_results([{"source": "MED", "pubTypeList": {"pubType": labels}}], [])
            kind, review, _ = classification.classify(article["source"], article["publication_types"])
            self.assertEqual(kind, expected)
            self.assertNotEqual(review, "confirmed")
