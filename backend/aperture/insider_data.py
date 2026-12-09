"""Pinned annual share counts and direct Form 4 purchase disclosures for Research."""

import csv
import gzip
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from importlib.resources import files
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from . import calendar, dated_sectors
from .domain import ResearchError
from .store import decode

PROVIDER = "insider_research"
VERSION = "original-form4-and-annual-shares-v1"
SEED_END = dated_sectors.SEED_END
EXTENSION_START = date(2024, 1, 1)
MIRROR = "https://huggingface.co/datasets/austin-starks/sec-ownership-disclosures"
TABLES = ("insider_filings", "insider_transactions")
SHARES_SEED = "0880ca4a9a547c310c0127342e033240ec263f6f15a3ef1700bd06b6d1ed2e18"
PURCHASE_SEED = "1cd150a0d9188a6d494aad3558d7143080ec1031a543d611109c4fdfebdeeb3a"
NEEDS_INPUTS = "In Data, choose your S&P 500 Research snapshot and select Add insider research inputs."
NOTE = (
    "Recent Insider Investment uses archived Form 4 purchase disclosures and estimated market values "
    "from original SEC annual filings. Missing disclosures stay neutral and older trading-plan flags "
    "can be incomplete. Estimated shares are not official index weights."
)
CU = re.compile(r"/companyfacts/CIK(\d{10})\.json\?\{\}$")
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
SHARE_TAGS = (
    "CommonStockSharesOutstanding",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def seed_file(name, expected):
    raw = files("aperture").joinpath(name).read_bytes()
    if digest(raw) != expected:
        raise ResearchError(
            "The bundled insider research data failed its integrity check."
        )
    return gzip.decompress(raw)


@lru_cache(maxsize=1)
def seed():
    shares = json.loads(seed_file("insider_shares_through_2023.json.gz", SHARES_SEED))
    purchases = defaultdict(list)
    raw = seed_file("insider_purchases_through_2023.csv.gz", PURCHASE_SEED)
    for row in csv.DictReader(io.StringIO(raw.decode())):
        purchases[row["issuer"].lstrip("0")].append(
            [row["filed"], row["reporting_owner"], float(row["dollars"])]
        )
    return shares, dict(purchases)


def require_coverage(kind, metadata, end):
    if kind != "imported" or not dated_sectors.historical_market(metadata):
        raise ResearchError(
            "Choose a historical S&P 500 Research snapshot for Recent Insider Investment."
        )
    if end > SEED_END and metadata.get(PROVIDER, {}).get("through", "") < str(end):
        through = metadata.get(PROVIDER, {}).get("through")
        raise ResearchError(
            f"Insider research inputs cover through {through}. Choose an earlier end date or refresh the inputs."
            if through
            else NEEDS_INPUTS
        )
    if end > SEED_END and metadata.get(dated_sectors.PROVIDER, {}).get(
        "through", ""
    ) < str(end):
        raise ResearchError(NEEDS_INPUTS)


def require_inputs(dataset, end):
    require_coverage(dataset.kind, dataset.metadata, end)
    if end > SEED_END and (
        dataset.insider_research is None or dataset.dated_sector_history is None
    ):
        raise ResearchError(NEEDS_INPUTS)


def available_after(filed):
    return calendar.sessions(filed + timedelta(days=1), filed + timedelta(days=10))[0]


def annual_shares(source, end, *, after=SEED_END):
    """Retain same-accession year-end assets and original outstanding/annual shares."""
    grouped = defaultdict(lambda: defaultdict(set))
    facts = source.get("facts", {}).get("us-gaap", {})
    for tag in ("Assets", *SHARE_TAGS):
        unit = "USD" if tag == "Assets" else "shares"
        for row in facts.get(tag, {}).get("units", {}).get(unit, ()):
            filed, period, accession = (
                row.get(k, "") for k in ("filed", "end", "accn")
            )
            if not (
                str(after) < filed <= str(end)
                and "1900-01-01" <= period <= filed
                and row.get("form") in ("10-K", "10-K/A")
                and ACCESSION.fullmatch(accession)
            ):
                continue
            start = row.get("start")
            instant = tag in ("Assets", SHARE_TAGS[0])
            if bool(start) == instant:
                continue
            if (
                start
                and not 330
                <= (date.fromisoformat(period) - date.fromisoformat(start)).days
                <= 400
            ):
                continue
            amount = row.get("val")
            if isinstance(amount, (int, float)) and isfinite(amount):
                grouped[filed, period, accession][tag].add((start, float(amount)))
    output = []
    for (filed, period, accession), values in sorted(grouped.items()):
        assets = values["Assets"]
        if len(assets) != 1:
            continue
        ((_, amount),) = assets
        if amount <= 0:
            continue
        for tag in SHARE_TAGS:
            candidates = values[tag]
            if len(candidates) != 1:
                continue
            ((_, count),) = candidates
            if count > 0:
                output.append([filed, period, accession, count, amount])
            break
    return output


def filed_extension(store, pinned, issuers, end):
    if not pinned:
        raise ResearchError(
            "Refresh SEC financial data for this Research snapshot before adding insider inputs."
        )
    shares = {}
    source_digests = {}
    with store.connect() as db:
        rows = db.execute(
            "SELECT id, resource, digest FROM observations WHERE provider='sec' "
            "AND resource LIKE '%/companyfacts/CIK%.json?{}'"
        )
        for item in rows:
            match = CU.search(item["resource"])
            if not match or item["id"] not in pinned:
                continue
            issuer = match[1].lstrip("0")
            if issuer not in issuers:
                continue
            if issuer in source_digests and source_digests[issuer] != item["digest"]:
                raise ResearchError(
                    "This snapshot has conflicting SEC observations for an issuer. Refresh SEC financial data."
                )
            content = observation_bytes(store, db, item)
            facts = json.loads(content)
            if str(facts.get("cik")).lstrip("0") != issuer:
                raise ResearchError(
                    "An original SEC companyfacts capture has an inconsistent issuer."
                )
            shares[issuer] = annual_shares(facts, end)
            source_digests[issuer] = item["digest"]
    return shares, source_digests


def observation_bytes(store, db, item):
    packed = db.execute(
        "SELECT body FROM observations WHERE id=?", (item["id"],)
    ).fetchone()[0]
    raw = (
        store._read_blob(db, item["digest"])
        if packed.startswith(b"@blob:")
        else gzip.decompress(packed)
    )
    if digest(raw) != item["digest"]:
        raise ResearchError(
            "A pinned insider research observation failed its integrity check."
        )
    return raw


def download_table(client, table, manifest, year, directory):
    (catalog,) = (
        r for r in manifest["tables"][table]["manifests"] if r["year"] == year
    )
    (file,) = catalog["files"]
    path = f"data/{table}/{year}.parquet"
    expected_size = file["size"]
    if (
        file["publicPath"] != path
        or not isinstance(expected_size, int)
        or not 0 < expected_size <= 100_000_000
        or not re.fullmatch(r"[a-f0-9]{64}", file["sha256"])
    ):
        raise ResearchError(
            "The Form 4 archive manifest returned unexpected file details."
        )
    target = directory / f"{table}-{year}.parquet"
    hasher = hashlib.sha256()
    size = 0
    with client.stream("GET", f"{MIRROR}/resolve/main/{path}") as response:
        response.raise_for_status()
        with target.open("wb") as handle:
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > expected_size:
                    raise ResearchError(
                        "The Form 4 archive changed while downloading. Retry the input refresh."
                    )
                hasher.update(chunk)
                handle.write(chunk)
    if size != expected_size or hasher.hexdigest() != file["sha256"]:
        raise ResearchError(
            "The Form 4 archive changed while downloading. Retry the input refresh."
        )
    return target, {"year": year, "table": table, "sha256": file["sha256"]}


def read_purchases(paths, issuers, end):
    import duckdb

    with duckdb.connect(config={"threads": 2}) as con:
        for table, files_for_table in paths.items():
            con.from_parquet(
                [str(p) for p in files_for_table], union_by_name=True
            ).create_view(table)
        coverage = con.execute(
            "SELECT max(filingDate) FROM insider_filings WHERE formType = '4'"
        ).fetchone()[0]
        if not coverage:
            raise ResearchError("The archive supplied no original Form 4 filings.")
        through = min(end, coverage)
        con.execute("CREATE TABLE chosen_issuers (cik VARCHAR)")
        con.executemany(
            "INSERT INTO chosen_issuers VALUES (?)", [(cik,) for cik in sorted(issuers)]
        )
        rows = con.execute(
            r"""
            WITH sole AS (
                SELECT accession, issuerCik, sha256(min(ownerCik))[:16] AS owner,
                       max(filingDate) AS filed
                FROM insider_filings
                JOIN chosen_issuers ON ltrim(issuerCik, '0') = cik
                WHERE formType = '4' AND filingDate BETWEEN ? AND ?
                GROUP BY accession, issuerCik
                HAVING count(DISTINCT ownerCik) = 1 AND bool_or(isOfficer OR isDirector)
                    AND NOT bool_or(coalesce(aff10b5One, false))
            )
            SELECT DISTINCT ltrim(t.issuerCik, '0') AS issuer, sole.owner, t.accession,
                   t.rowSk AS row_key, greatest(sole.filed, t.availableAt::DATE) AS disclosed,
                   t.shares * t.pricePerShare AS dollars
            FROM insider_transactions t JOIN sole USING(accession, issuerCik)
            WHERE t.availableAt >= CAST(? AS DATE) AND t.availableAt < CAST(? AS DATE) + INTERVAL 1 DAY
                AND t.formType = '4' AND t.rowKind = 'nonderiv' AND t.transactionCode = 'P'
                AND t.acquiredDisposed = 'A' AND t.directIndirect = 'D'
                AND NOT coalesce(t.equitySwapInvolved, false)
                AND t.shares > 0 AND t.pricePerShare > 0
                AND isfinite(t.shares * t.pricePerShare)
                AND datediff('day', t.transactionDate, sole.filed) BETWEEN 0 AND 10
                AND regexp_matches(lower(t.securityTitle), '(common (stock|shares)|ordinary shares)')
            ORDER BY disclosed, issuer, sole.owner, t.accession, row_key
            """,
            (EXTENSION_START, through, EXTENSION_START, through),
        ).fetchall()
    purchases = defaultdict(list)
    for issuer, owner, _, _, filed, dollars in rows:
        purchases[issuer].append([str(filed), owner, dollars])
    return dict(purchases), through


def mirror_purchases(client, issuers, end, progress):
    import duckdb

    try:
        response = client.get(f"{MIRROR}/raw/main/snapshot.json")
        response.raise_for_status()
        manifest = response.json()
        timestamp = datetime.fromisoformat(manifest["generatedAt"])
        if (
            manifest["schemaVersion"] != 1
            or manifest["dataset"] != MIRROR.split("/datasets/")[1]
        ):
            raise ResearchError(
                "This version of the Form 4 archive manifest is unsupported."
            )
        wanted = min(end, timestamp.date())
        if wanted < EXTENSION_START:
            raise ResearchError(
                "The Form 4 archive does not cover the requested period."
            )
        years = range(EXTENSION_START.year, wanted.year + 1)
        receipts = []
        with TemporaryDirectory(prefix="aperture-form4-") as scratch:
            paths = {table: [] for table in TABLES}
            for table in TABLES:
                for year in years:
                    progress(
                        45 + 40 * len(receipts) // (len(TABLES) * len(years)),
                        f"Checking original Form 4 archive for {year}",
                    )
                    path, receipt = download_table(
                        client, table, manifest, year, Path(scratch)
                    )
                    paths[table].append(path)
                    receipts.append(receipt)
            purchases, through = read_purchases(paths, issuers, wanted)
        return (
            purchases,
            through,
            {"manifest_sha256": digest(response.content), "files": receipts},
        )
    except ResearchError:
        raise
    except (
        httpx.HTTPError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        duckdb.Error,
    ) as exc:
        raise ResearchError(
            "The public Form 4 archive could not be verified. Retry Add insider research inputs in Data."
        ) from exc


def attach(store, identifier, progress, *, client=None):
    summary = next((r for r in store.datasets() if r["id"] == identifier), None)
    if (
        not summary
        or summary["kind"] != "imported"
        or not dated_sectors.historical_market(summary.get("metadata", {}))
    ):
        raise ResearchError("Choose an available historical S&P 500 Research snapshot.")
    end = date.fromisoformat(summary["end"])
    metadata = summary.get("metadata", {})
    if end <= SEED_END or metadata.get(PROVIDER, {}).get("through", "") >= str(end):
        return summary

    # Use the same dated archive as the older research workflows. This derives
    # a new snapshot when necessary and never modifies the price parent.
    summary = dated_sectors.attach(
        store, identifier, lambda n, msg: progress(n // 3, msg)
    )
    metadata = summary["metadata"]
    with store.connect() as db:
        (parent,) = db.execute(
            "SELECT body FROM datasets WHERE id=?", (summary["id"],)
        ).fetchone()
        sectors = decode(parent)["sectors"]
    timeline = (
        *dated_sectors.development_archive(),
        *dated_sectors.load_extension(store, metadata),
    )
    issuers = {
        row[1].lstrip("0")
        for revision in timeline
        for row in revision["rows"].values()
        if row[1]
    }
    progress(35, "Checking original annual shares and reported assets")
    shares, captures = filed_extension(
        store,
        set(metadata.get("fundamentals", {}).get("observation_ids", ())),
        issuers,
        end,
    )
    if not captures:
        raise ResearchError(
            "No original SEC companyfacts captures were found. Refresh SEC financial data and retry."
        )
    if client is None:
        with httpx.Client(timeout=45, follow_redirects=True) as owned:
            purchases, through, source = mirror_purchases(owned, issuers, end, progress)
    else:
        purchases, through, source = mirror_purchases(client, issuers, end, progress)
    if through < EXTENSION_START:
        raise ResearchError(
            "The Form 4 archive did not supply any coverage after 2023."
        )
    shares = {
        cik: [r for r in records if r[0] <= str(through)]
        for cik, records in shares.items()
    }
    raw = json.dumps(
        {"shares": shares, "purchases": purchases},
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    checksum = digest(raw)
    identity = json.dumps(
        {
            "parent": summary["digest"],
            "data": checksum,
            "through": str(through),
            "source": source,
            "version": VERSION,
            "companyfacts": captures,
        },
        sort_keys=True,
    ).encode()
    observation = store.observe(PROVIDER, f"snapshot:{checksum}", raw)
    new = {
        **metadata,
        PROVIDER: {
            "version": VERSION,
            "through": str(through),
            "observation_id": observation,
            "sha256": checksum,
            "form4_count": sum(len(rows) for rows in purchases.values()),
            "share_count": sum(len(rows) for rows in shares.values()),
            "source": MIRROR,
        },
    }
    return store.save_metadata_snapshot(
        summary["id"], digest(identity), sectors, new, identity, NOTE
    )


def load_extension(store, metadata):
    info = metadata.get(PROVIDER)
    if not info:
        return None
    with store.connect() as db:
        row = db.execute(
            "SELECT id, digest FROM observations WHERE id=? AND provider=?",
            (info["observation_id"], PROVIDER),
        ).fetchone()
        if not row or row["digest"] != info["sha256"] or info["version"] != VERSION:
            raise ResearchError(
                "The pinned insider research inputs are missing or incompatible. Refresh them in Data."
            )
        raw = observation_bytes(store, db, row)
    return json.loads(raw)
