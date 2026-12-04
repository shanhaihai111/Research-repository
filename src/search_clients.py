"""Bounded, paginated scholarly API clients. Incomplete searches raise, never mean zero."""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from xml.etree import ElementTree as ET


class SearchError(RuntimeError):
    pass


class Client:
    _lock = threading.Lock()
    _next_ncbi = 0.0

    def __init__(self, max_records=30000):
        self.max_records = max_records
        self.requests = []

    def request(self, url, params=None, *, method="GET", source="", raw=False):
        data = urllib.parse.urlencode(params or {}).encode() if method == "POST" else None
        if method == "GET" and params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = {"User-Agent": "PsychiatryFrontiersWeekly/3.0 (https://github.com/shanhaihai111/Research-repository)"}
        last = None
        for attempt in range(4):
            try:
                if source == "PubMed":
                    with Client._lock:
                        delay = Client._next_ncbi - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                        Client._next_ncbi = time.monotonic() + 0.4
                req = urllib.request.Request(url, data=data, headers=headers, method=method)
                with urllib.request.urlopen(req, timeout=30) as response:
                    body = response.read()
                    self.requests.append({"source": source, "status": response.status, "url": url.split("?")[0], "method": method})
                    return body if raw else json.loads(body)
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError) as exc:
                code = getattr(exc, "code", None)
                # Bad syntax and unauthorized requests need a code change, not another request.
                if code in (400, 401, 403, 404, 414):
                    raise SearchError(f"{source} HTTP {code}: request rejected") from exc
                last = f"{source} HTTP {code or type(exc).__name__}"
                if attempt == 3:
                    break
                retry = getattr(exc, "headers", {}).get("Retry-After", "") if hasattr(exc, "headers") else ""
                pause = min(60, int(retry)) if str(retry).isdigit() else min(30, 2 ** attempt + random.random())
                time.sleep(pause)
        raise SearchError(f"{last}; retries exhausted")

    def pubmed(self, query, start, end):
        base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
        contact = os.getenv("NCBI_CONTACT_EMAIL", "").strip()
        common = {"db": "pubmed", "tool": "PsychiatryFrontiersWeekly"}
        if contact: common["email"] = contact
        lo = (end - dt.timedelta(days=89)).strftime("%Y/%m/%d")
        hi = end.strftime("%Y/%m/%d")
        searches = [f'({query}) AND ("{start:%Y/%m/%d}"[Date - Publication] : "{hi}"[Date - Publication])']
        # PubMed ESearch cannot reliably return beyond its 10,000-ID ceiling.
        # Partition the new-record backfill into 15-day intervals, including
        # both ends, and deduplicate overlapping publication/entry results.
        cursor = end - dt.timedelta(days=89)
        while cursor <= end:
            stop = min(cursor + dt.timedelta(days=14), end)
            searches.append(f'({query}) AND ("{cursor:%Y/%m/%d}"[Date - Create] : "{stop:%Y/%m/%d}"[Date - Create])')
            cursor = stop + dt.timedelta(days=1)
        ids = []
        counts = []
        for term in searches:
            offset = 0
            while True:
                params = {**common, "term": term, "retmode": "json", "retstart": offset, "retmax": 200}
                raw = self.request(base + "esearch.fcgi", params, method="POST", source="PubMed")
                result = raw["esearchresult"]
                count = int(result["count"])
                if offset == 0:
                    counts.append(count)
                if count > min(self.max_records, 9999):
                    raise SearchError(f"PubMed date interval has {count} records; split interval further or raise configured cap")
                page = result["idlist"]
                ids.extend(page)
                offset += len(page)
                if offset >= count:
                    break
                if not page:
                    raise SearchError("PubMed returned an empty page before count was exhausted")
        ids = list(dict.fromkeys(ids))
        if len(ids) > self.max_records:
            raise SearchError(f"PubMed union has {len(ids)} records; configured retrieval cap {self.max_records} reached")
        rows = []
        for i in range(0, len(ids), 100):
            chunk = ids[i:i+100]
            raw = self.request(base + "esummary.fcgi", {**common,"id": ",".join(chunk),"retmode":"json"}, method="POST", source="PubMed")
            xml = self.request(base + "efetch.fcgi", {**common,"id": ",".join(chunk),"retmode":"xml"}, method="POST", source="PubMed", raw=True)
            abstracts = {}
            electronic_dates = {}
            for article in ET.fromstring(xml).findall(".//PubmedArticle"):
                pmid = article.findtext(".//PMID") or ""
                abstracts[pmid] = " ".join("".join(n.itertext()).strip() for n in article.findall(".//Abstract/AbstractText")).strip()
                for node in article.findall(".//Article/ArticleDate"):
                    if node.attrib.get("DateType", "Electronic").lower() != "electronic":
                        continue
                    y, m, d = (node.findtext(k) for k in ("Year", "Month", "Day"))
                    if y and m and d:
                        try: electronic_dates[pmid] = dt.date(int(y), int(m), int(d)).isoformat()
                        except ValueError: pass
            for pmid in chunk:
                item = raw.get("result", {}).get(pmid)
                if not item:
                    raise SearchError(f"PubMed summary missing PMID {pmid}")
                identifiers = {x.get("idtype"): x.get("value") for x in item.get("articleids", []) if isinstance(x, dict)}
                rows.append({"pmid": pmid, "doi": identifiers.get("doi", ""), "title": item.get("title", "").rstrip("."),
                             "journal": item.get("fulljournalname") or item.get("source", ""),
                             "date_sources": {"pubmed_article_electronic": electronic_dates.get(pmid, ""),
                                              "pubmed_epub": item.get("epubdate", ""), "pubmed_print": item.get("pubdate", "")},
                             "abstract": abstracts.get(pmid, ""), "type": ",".join(item.get("pubtype", [])[:4]),
                             "publisher_url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "sources": ["PubMed"]})
        return rows, {"query": searches, "returned_publication_date": counts[0],
                      "returned_entry_date_intervals": counts[1:],
                      "returned_entry_date_sum": sum(counts[1:]),
                      "retrieved": len(rows), "paging_complete": True}

    def crossref(self, query, end):
        url = "https://api.crossref.org/works"
        filt = f"from-pub-date:{end-dt.timedelta(days=89)},until-pub-date:{end},type:journal-article"
        cursor = "*"
        rows = []
        total = None
        while True:
            raw = self.request(url, {"query.bibliographic": query, "filter": filt, "rows": 100, "cursor": cursor}, source="Crossref")
            msg = raw["message"]
            total = msg.get("total-results", 0)
            page = msg.get("items", [])
            rows.extend(page)
            if not page or len(page) < 100:
                break
            if len(rows) >= self.max_records:
                raise SearchError("Crossref paging cap reached before a terminal page")
            next_cursor = msg.get("next-cursor")
            if not next_cursor or next_cursor == cursor:
                raise SearchError("Crossref cursor did not advance")
            cursor = next_cursor
        return rows, {"query": query, "returned": total, "retrieved": len(rows), "paging_complete": True}

    def openalex(self, query, end):
        cursor = "*"
        rows = []
        total = None
        while True:
            raw = self.request("https://api.openalex.org/works", {"search": query,
                "filter": f"from_publication_date:{end-dt.timedelta(days=89)},to_publication_date:{end},type:article",
                "per_page": 100, "cursor": cursor,
                **({"api_key": os.environ["OPENALEX_API_KEY"]} if os.getenv("OPENALEX_API_KEY") else {})}, source="OpenAlex")
            total = raw.get("meta", {}).get("count", 0)
            page = raw.get("results", [])
            rows.extend(page)
            if not page or len(page) < 100:
                break
            if len(rows) >= self.max_records:
                raise SearchError("OpenAlex paging cap reached before a terminal page")
            next_cursor = raw.get("meta", {}).get("next_cursor")
            if not next_cursor or next_cursor == cursor:
                raise SearchError("OpenAlex cursor did not advance")
            cursor = next_cursor
        return rows, {"query": query, "returned": total, "retrieved": len(rows), "paging_complete": True}

    def europepmc(self, query, end):
        cursor = "*"
        rows = []
        total = None
        dated = f"({query}) AND FIRST_PDATE:[{end-dt.timedelta(days=89)} TO {end}]"
        while True:
            raw = self.request("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                {"query": dated, "format": "json", "resultType": "core", "pageSize": 100, "cursorMark": cursor}, source="Europe PMC")
            total = raw.get("hitCount", 0)
            page = raw.get("resultList", {}).get("result", [])
            rows.extend(page)
            if not page or len(rows) >= total:
                break
            if len(rows) >= self.max_records:
                raise SearchError("Europe PMC paging cap reached before count was exhausted")
            next_cursor = raw.get("nextCursorMark")
            if not next_cursor or next_cursor == cursor:
                raise SearchError("Europe PMC cursor did not advance")
            cursor = next_cursor
        return rows, {"query": dated, "returned": total, "retrieved": len(rows), "paging_complete": True}
