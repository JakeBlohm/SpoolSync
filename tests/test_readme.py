from pathlib import Path


def test_readme_headings():
    readme = Path(__file__).resolve().parent.parent / "README.md"
    text = readme.read_text(encoding="utf-8")

    for heading in (
        "## Storage and moisture",
        "## Printer control",
        "## Install the web app on your phone",
    ):
        assert heading in text
