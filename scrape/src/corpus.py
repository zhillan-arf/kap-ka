import gzip
import json
import os
from pathlib import Path

from lxml import etree as ET

DATA = Path(os.environ.get("CORPUS", "/data"))
OUT = Path(os.environ.get("ANALYSIS", "/out"))


def lines(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def index():
    d = {}
    for r in lines(DATA / "objects.jsonl"):
        d.setdefault(r["ref"], {})[r["role"]] = r
    return d


def file_for(row):
    return DATA / row["key"]


def jats(rows):
    return ET.parse(
        str(file_for(rows["xml"])),
        parser=ET.XMLParser(no_network=True, resolve_entities=False, load_dtd=False),
    ).getroot()


def text(e):
    return " ".join("".join(e.itertext()).split()) if e is not None else ""


def derived(row):
    return OUT / "pages" / (row["sha"] + ".json.gz")


def read_pdf(row):
    with gzip.open(derived(row)) as f:
        return json.load(f)
