"""Package only the in-game addon for Options > AddOns in the Brave profile."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def build() -> Path:
    root = Path(__file__).resolve().parent
    archive = root.parent / "artifacts" / "ZoneGuide.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "w", ZIP_DEFLATED) as output:
        for suffix in ("toc", "lua"):
            path = root / "ZoneGuide" / f"ZoneGuide.{suffix}"
            output.write(path, path.relative_to(root).as_posix())
    return archive


if __name__ == "__main__":
    print(build())
