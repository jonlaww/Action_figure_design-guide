"""Map bone names from common rigs to figure joint roles. Pure Python.

A role names the joint at the head of the bone: the forearm bone carries the
elbow. Covers Unreal mannequin, Rigify and Mixamo naming. Anything unmatched
has no joint and its geometry merges into the nearest ancestor that has one.
"""

import re

_PREFIX = re.compile(r"^(mixamorig\d*:|def-|org-|mch-)")
_HELPER = re.compile(r"twist|roll|ik|pole|corrective|helper|clavicle|toe|ball|heel|_end$")
_ROLES = [
    ("finger", r"thumb|index|middle|ring|pinky|finger"),
    ("elbow", r"lower_?arm|fore_?arm"),
    ("shoulder", r"upper_?arm|^(left|right)_?arm$|^arm$"),
    ("wrist", r"hand"),
    ("hip", r"thigh|up_?leg|upper_?leg"),
    ("knee", r"calf|shin|lower_?leg|^(left|right)_?leg$|^leg$"),
    ("ankle", r"foot"),
    ("neck", r"neck"),
    ("head", r"head"),
    ("waist", r"spine"),
]
_SUFFIX = re.compile(r"[._\-][lr]($|[._\-]\d*$)")
_SIDE = [
    ("L", r"(^|[._\-])l($|[._\-]\d*$)|left"),
    ("R", r"(^|[._\-])r($|[._\-]\d*$)|right"),
]


def clean(name):
    return _PREFIX.sub("", name.lower())


def side(name):
    """'L', 'R' or '' for a centre bone."""
    n = clean(name)
    for label, pattern in _SIDE:
        if re.search(pattern, n):
            return label
    return ""


def pair_key(name):
    """Name with its side marker removed, so a left and right bone match."""
    return re.sub(r"left|right", "", _SUFFIX.sub("", clean(name)))


def role(name):
    """Joint role for a bone name, or None when the bone gets no joint."""
    n = clean(name)
    # Strip the side marker so 'left' and suffixes do not confuse matching.
    core = _SUFFIX.sub("", n)
    if _HELPER.search(core):
        return None
    for label, pattern in _ROLES:
        if re.search(pattern, core):
            return label
    return None


def assign(parents):
    """Resolve roles for a whole skeleton.

    parents maps bone name to parent name or None. Returns {bone: role} for the
    bones that become joints. A root bone has nothing to articulate against,
    and a chain of bones with one role (several spine bones, a limb split in
    two) yields one joint, at its first bone. Finger chains keep every joint.
    """
    result = {}

    def carried(bone):
        # Role of the segment this bone's geometry belongs to.
        while bone is not None:
            if bone in result:
                return result[bone]
            bone = parents[bone]
        return None

    def depth(bone):
        d = 0
        while parents[bone] is not None:
            bone = parents[bone]
            d += 1
        return d

    for bone in sorted(parents, key=depth):
        r = role(bone)
        if r is None or parents[bone] is None:
            continue
        if r != "finger" and carried(parents[bone]) == r:
            continue
        result[bone] = r
    return result
