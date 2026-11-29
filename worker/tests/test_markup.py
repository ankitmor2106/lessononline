from app.ink.markup import MarkupError, parse_markup, safe_parse


def test_parse_scripts_fraction_and_sqrt() -> None:
    tree = parse_markup("v = frac(ds,dt) => sqrt(x^2)")
    assert tree.kind == "seq"
    assert any(node.kind == "frac" for node in tree.children)
    assert any(node.kind == "sqrt" for node in tree.children)


def test_parse_escapes_and_forced_line() -> None:
    tree = parse_markup(r"x\^2\n=>")
    assert any(node.kind == "break" for node in tree.children)
    assert any(node.value == "⇒" for node in tree.children)


def test_invalid_input_degrades_to_literal() -> None:
    assert safe_parse("frac(x,y").kind == "seq"
    try:
        parse_markup("x^{2")
    except MarkupError:
        pass
    else:
        raise AssertionError("expected malformed group to fail")
