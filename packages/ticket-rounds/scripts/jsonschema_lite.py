"""Small JSON Schema validator (stdlib only).

Supports the keywords the ticket-rounds config schema uses: type (single or
list), properties, required, additionalProperties (bool or schema),
patternProperties, items, enum, const, minimum, maximum, minLength,
pattern, minItems, uniqueItems, oneOf, anyOf, $ref to "#/$defs/<name>" or
"#/definitions/<name>". Unknown keywords are ignored, as the spec allows.
"""

import re

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def validate(instance, schema):
    """Return a list of 'path: message' errors (empty when valid)."""
    errors = []
    _check(instance, schema, schema, "$", errors)
    return errors


def _resolve(root, ref):
    if not ref.startswith("#/"):
        raise ValueError("only local $ref is supported: %s" % ref)
    node = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _check(value, schema, root, path, errors):
    if schema is True or schema == {}:
        return
    if schema is False:
        errors.append("%s: not allowed" % path)
        return
    if "$ref" in schema:
        _check(value, _resolve(root, schema["$ref"]), root, path, errors)
        return
    types = schema.get("type")
    if types is not None:
        types = types if isinstance(types, list) else [types]
        if not any(_TYPES[t](value) for t in types):
            errors.append("%s: expected %s, got %s" % (path, " or ".join(types), _name(value)))
            return
    if "const" in schema and value != schema["const"]:
        errors.append("%s: must be %r" % (path, schema["const"]))
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: %r is not one of %s" % (path, value, schema["enum"]))
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append("%s: shorter than %d" % (path, schema["minLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: %r does not match %s" % (path, value, schema["pattern"]))
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s: below minimum %s" % (path, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s: above maximum %s" % (path, schema["maximum"]))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append("%s: fewer than %d items" % (path, schema["minItems"]))
        if schema.get("uniqueItems") and len({repr(v) for v in value}) != len(value):
            errors.append("%s: items must be unique" % path)
        if "items" in schema:
            for i, item in enumerate(value):
                _check(item, schema["items"], root, "%s[%d]" % (path, i), errors)
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append("%s: missing required '%s'" % (path, key))
        props = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            sub = "%s.%s" % (path, key)
            matched = False
            if key in props:
                _check(item, props[key], root, sub, errors)
                matched = True
            for pat, pschema in patterns.items():
                if re.search(pat, key):
                    _check(item, pschema, root, sub, errors)
                    matched = True
            if not matched:
                if extra is False:
                    errors.append("%s: unknown key" % sub)
                elif isinstance(extra, dict):
                    _check(item, extra, root, sub, errors)
    for keyword in ("oneOf", "anyOf"):
        if keyword in schema:
            passing = 0
            for option in schema[keyword]:
                sub_errors = []
                _check(value, option, root, path, sub_errors)
                passing += not sub_errors
            if (keyword == "oneOf" and passing != 1) or (keyword == "anyOf" and passing == 0):
                errors.append("%s: does not match %s" % (path, keyword))


def _name(value):
    for name, test in _TYPES.items():
        if name not in ("number",) and test(value):
            return name
    return type(value).__name__
