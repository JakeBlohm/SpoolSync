from pathlib import Path

CSS_PATH = Path(__file__).resolve().parents[1] / "site" / "css" / "style.css"


def _declarations(selector: str) -> str:
    css = CSS_PATH.read_text(encoding="utf-8")
    start = css.find(selector)
    assert start != -1, f"missing selector {selector}"

    brace = css.find("{", start)
    assert brace != -1, f"missing rule block for {selector}"

    end = css.find("}", brace)
    assert end != -1, f"missing closing brace for {selector}"

    return css[brace + 1 : end]


def test_control_card_spacing_rules():
    for selector in (
        ".control-card .control-row",
        ".control-card .jog-pad",
        ".control-card .jog-grid",
    ):
        declarations = _declarations(selector)
        assert "gap" in declarations, f"{selector} must set gap"
