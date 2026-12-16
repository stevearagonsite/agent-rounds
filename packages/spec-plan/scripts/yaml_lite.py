"""Minimal YAML subset reader (stdlib only).

Covers what OpenSpec config and schema files use: block mappings, block
sequences (including `- key: value` items), block scalars (| and >, with
- / + chomping), flow sequences of scalars, quoted and plain scalars, and
comments. Anchors, tags, multi-document streams and flow mappings with
nesting are out of scope; unsupported input raises YamlError.
"""

import json
import re

__all__ = ["YamlError", "loads", "load_file"]


class YamlError(ValueError):
    pass


def load_file(path):
    with open(path, encoding="utf-8") as fh:
        return loads(fh.read())


def loads(text):
    parser = _Parser(text.replace("\t", "    ").splitlines())
    i = parser.next_sig(0)
    if i is None:
        return None
    value = parser.parse_node(-1)
    if parser.next_sig(parser.pos) is not None:
        raise YamlError("unexpected content at line %d" % (parser.pos + 1))
    return value


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _strip_comment(s):
    out, quote = [], None
    for idx, ch in enumerate(s):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"') and (idx == 0 or s[idx - 1] in " [,{:"):
            quote = ch
        elif ch == "#" and (idx == 0 or s[idx - 1] == " "):
            break
        out.append(ch)
    return "".join(out).rstrip()


_KEY_RE = re.compile(r"""^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^'"\s][^:]*?)\s*:(?:\s+|$)(.*)$""")


def _split_key(content):
    m = _KEY_RE.match(content)
    if not m:
        return None
    key = m.group(1)
    if key[:1] in ("'", '"'):
        key = _scalar(key)
    return key, m.group(2)


def _scalar(raw):
    s = raw.strip()
    if s == "":
        return None
    if s.startswith('"'):
        if not s.endswith('"') or len(s) < 2:
            raise YamlError("unterminated string: %s" % s)
        return json.loads(s)
    if s.startswith("'"):
        if not s.endswith("'") or len(s) < 2:
            raise YamlError("unterminated string: %s" % s)
        return s[1:-1].replace("''", "'")
    if s.startswith("["):
        if not s.endswith("]"):
            raise YamlError("unterminated flow sequence: %s" % s)
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_scalar(part) for part in _split_flow(inner)]
    if s.startswith("{"):
        if s == "{}":
            return {}
        raise YamlError("flow mappings are not supported: %s" % s)
    if s in ("null", "~", "Null", "NULL"):
        return None
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?\d+\.\d+", s):
        return float(s)
    return s


def _split_flow(inner):
    parts, buf, quote = [], [], None
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf))
            buf = []
        elif ch in "[]{}":
            raise YamlError("nested flow collections are not supported")
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts]


class _Parser:
    def __init__(self, lines):
        self.lines = lines
        self.pos = 0

    def next_sig(self, i):
        while i < len(self.lines):
            stripped = self.lines[i].strip()
            if stripped and not stripped.startswith("#") and stripped != "---":
                return i
            i += 1
        return None

    def parse_node(self, parent_indent):
        i = self.next_sig(self.pos)
        if i is None:
            return None
        ind = _indent(self.lines[i])
        if ind <= parent_indent:
            return None
        content = self.lines[i].strip()
        if content == "-" or content.startswith("- "):
            return self.parse_seq(ind)
        if _split_key(_strip_comment(content)) is not None:
            return self.parse_map(ind)
        self.pos = i + 1
        return _scalar(_strip_comment(content))

    def parse_map(self, ind):
        out = {}
        while True:
            i = self.next_sig(self.pos)
            if i is None:
                break
            line = self.lines[i]
            if _indent(line) < ind:
                break
            if _indent(line) > ind:
                raise YamlError("bad indentation at line %d" % (i + 1))
            content = _strip_comment(line.strip())
            if content == "-" or content.startswith("- "):
                break
            kv = _split_key(content)
            if kv is None:
                raise YamlError("expected 'key: value' at line %d" % (i + 1))
            key, rest = kv
            self.pos = i + 1
            if rest[:1] in ("|", ">"):
                out[key] = self.block_scalar(rest, ind)
            elif rest == "":
                j = self.next_sig(self.pos)
                if j is not None and _indent(self.lines[j]) == ind and self.lines[j].strip().startswith("-"):
                    out[key] = self.parse_seq(ind)
                else:
                    out[key] = self.parse_node(ind)
            else:
                out[key] = _scalar(rest)
        return out

    def parse_seq(self, ind):
        out = []
        while True:
            i = self.next_sig(self.pos)
            if i is None:
                break
            line = self.lines[i]
            stripped = line.strip()
            if _indent(line) != ind or not (stripped == "-" or stripped.startswith("- ")):
                if _indent(line) > ind:
                    raise YamlError("bad indentation at line %d" % (i + 1))
                break
            rest = stripped[1:].lstrip(" ")
            if rest == "" or rest.startswith("#"):
                self.pos = i + 1
                out.append(self.parse_node(ind))
                continue
            item_indent = ind + (len(stripped) - len(rest))
            content = _strip_comment(rest)
            if rest.startswith("- ") or _split_key(content) is not None:
                self.lines[i] = " " * item_indent + rest
                self.pos = i
                out.append(self.parse_node(ind))
            else:
                self.pos = i + 1
                out.append(_scalar(content))
        return out

    def block_scalar(self, header, ind):
        style = header[0]
        chomp = header[1:2] if header[1:2] in ("-", "+") else ""
        body, block_ind = [], None
        i = self.pos
        while i < len(self.lines):
            line = self.lines[i]
            if line.strip() == "":
                body.append("")
                i += 1
                continue
            li = _indent(line)
            if block_ind is None:
                if li <= ind:
                    break
                block_ind = li
            if li < block_ind:
                break
            body.append(line[block_ind:])
            i += 1
        self.pos = i
        trailing = 0
        while body and body[-1] == "":
            body.pop()
            trailing += 1
        if style == "|":
            text = "\n".join(body)
        else:
            text = re.sub(r"(?<!\n)\n(?!\n)", " ", "\n".join(body))
        if not body:
            return ""
        if chomp == "-":
            return text
        if chomp == "+":
            return text + "\n" * (trailing + 1)
        return text + "\n"
