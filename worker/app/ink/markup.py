"""A small recursive-descent parser for teacher-friendly math notation."""

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class Node:
    kind: str
    value: str = ""
    children: list["Node"] = field(default_factory=list)


class MarkupError(ValueError):
    """Malformed mini-markup expression."""


class Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def parse(self) -> Node:
        result = self.sequence()
        if self.pos != len(self.text):
            raise MarkupError(f"Unexpected character at {self.pos}")
        return result

    def sequence(self, stop: str | None = None) -> Node:
        children: list[Node] = []
        while self.pos < len(self.text):
            if stop and self.text[self.pos] == stop:
                break
            if self.text.startswith("=>", self.pos):
                self.pos += 2
                node = Node("glyph", "⇒")
            elif self.text.startswith("->", self.pos):
                self.pos += 2
                node = Node("glyph", "→")
            elif self.text.startswith("\\n", self.pos):
                self.pos += 2
                node = Node("break")
            elif self.text[self.pos] == "~":
                self.pos += 1
                node = Node("space", "thin")
            elif self.text[self.pos] == "\\":
                self.pos += 1
                if self.pos >= len(self.text):
                    raise MarkupError("Trailing escape")
                node = Node("glyph", self.text[self.pos])
                self.pos += 1
            elif self.text.startswith("frac(", self.pos):
                node = self.function("frac", 2)
            elif self.text.startswith("sqrt(", self.pos):
                node = self.function("sqrt", 1)
            elif self.text[self.pos] == "{":
                self.pos += 1
                node = self.sequence("}")
                if self.pos >= len(self.text) or self.text[self.pos] != "}":
                    raise MarkupError("Unclosed group")
                self.pos += 1
                node.kind = "group"
            elif self.text[self.pos] in "^_":
                if not children:
                    raise MarkupError("Script has no base")
                kind = "sup" if self.text[self.pos] == "^" else "sub"
                self.pos += 1
                script = self.script_argument()
                base = children.pop()
                children.append(Node("script", kind, [base, script]))
                continue
            elif self.text[self.pos] == "}" and stop is None:
                raise MarkupError("Unmatched closing brace")
            else:
                char = self.text[self.pos]
                self.pos += 1
                node = Node("space", "normal") if char == " " else Node("glyph", char)
            children.append(node)
        return Node("seq", children=children)

    def function(self, name: str, arity: int) -> Node:
        self.pos += len(name) + 1
        args: list[Node] = []
        for index in range(arity):
            args.append(self.sequence("," if index == 0 and arity == 2 else ")"))
            expected = "," if index == 0 and arity == 2 else ")"
            if self.pos >= len(self.text) or self.text[self.pos] != expected:
                raise MarkupError(f"Malformed {name} expression")
            self.pos += 1
        return Node(name, children=args)

    def script_argument(self) -> Node:
        if self.pos >= len(self.text):
            raise MarkupError("Missing script argument")
        if self.text[self.pos] == "{":
            self.pos += 1
            result = self.sequence("}")
            if self.pos >= len(self.text) or self.text[self.pos] != "}":
                raise MarkupError("Unclosed script group")
            self.pos += 1
            return result
        char = self.text[self.pos]
        self.pos += 1
        return Node("glyph", char)


def parse_markup(text: str) -> Node:
    return Parser(text).parse()


def safe_parse(text: str) -> Node:
    try:
        return parse_markup(text)
    except MarkupError as exc:
        logger.warning("Invalid mini-markup; drawing literal text: %s", exc)
        return Node("seq", children=[Node("glyph", char) for char in text])
