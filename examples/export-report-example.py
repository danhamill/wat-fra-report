"""Export an HTML report archive without raw inputs or machine-local paths."""

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path, PureWindowsPath
import re
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit


class LocalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        self.paths.extend(value for key, value in attrs if key in {"href", "src"} and value)


def export(archive: Path, study: PureWindowsPath, destination: Path) -> None:
    if not study.is_absolute() or not archive.is_dir() or archive.name != study.name:
        raise ValueError("Supply the study's absolute Windows path and its matching archive folder")
    if destination.exists():
        raise FileExistsError(destination)

    parts = [study.drive, *study.parts[1:]]
    prefix = re.compile(r"[\\/]+".join(map(re.escape, parts)) + r"(?=$|[\\/\s\"'<>])", re.IGNORECASE)
    absolute_path = re.compile(r"\b(?:[a-z]:[\\/]|file:/{2,})|(?<![\\\w])\\\\[^\\\s]+\\", re.IGNORECASE)
    candidates = sorted(
        path for path in archive.rglob("*")
        if path.is_file() and path.name in {"catalog.html", "catalog.json", "manifest.json", "report.html"}
        and "sources" not in path.relative_to(archive).parts
    )
    if not candidates:
        raise ValueError("No report files found")

    with TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / destination.name
        for source in candidates:
            text = prefix.sub(study.name, source.read_text(encoding="utf-8"))
            if source.name == "manifest.json":
                manifest = json.loads(text)
                manifest["artifacts"]["sources"] = []
                for record in manifest["sources"]:
                    record["archived_path"] = None
                manifest["limitations"].append(
                    "Example export: source paths start at the study folder, and raw source copies are omitted. "
                    "Fingerprints identify the original capture."
                )
                text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
            if absolute_path.search(text):
                raise ValueError(f"Unredacted local path in {source.relative_to(archive)}")
            target = staged / source.relative_to(archive)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        for page in staged.rglob("*.html"):
            links = LocalLinks()
            links.feed(page.read_text(encoding="utf-8"))
            for link in links.paths:
                url = urlsplit(link)
                if not url.scheme and not url.netloc and url.path:
                    target = (page.parent / unquote(url.path)).resolve()
                    if not target.is_relative_to(staged.resolve()) or not target.is_file():
                        raise ValueError(f"Broken local link in {page.relative_to(staged)}: {link}")
        staged.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Archived study folder, outside the original study")
    parser.add_argument("study", type=PureWindowsPath, help="Original study path to strip")
    parser.add_argument("destination", type=Path, help="New destination folder; its parent must exist")
    args = parser.parse_args()
    export(args.archive, args.study, args.destination)
