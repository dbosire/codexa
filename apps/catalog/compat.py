"""Product compatibility: version-constraint parsing, auto-detection from packages, and buyer checks.

Constraint syntax (Composer/npm style): "^8.1", "~2.3", ">=8.1 <9.0", "8.2.*", "8.x", "6.4 - 6.6",
"^10.0 || ^11.0", "*", or an exact version.
"""
import re

TECHNOLOGIES = [
    ("php", "PHP"), ("laravel", "Laravel"), ("symfony", "Symfony"), ("codeigniter", "CodeIgniter"),
    ("wordpress", "WordPress"), ("woocommerce", "WooCommerce"),
    ("node", "Node.js"), ("react", "React"), ("vue", "Vue"), ("nextjs", "Next.js"), ("angular", "Angular"),
    ("python", "Python"), ("django", "Django"), ("flask", "Flask"), ("fastapi", "FastAPI"),
    ("dart", "Dart"), ("flutter", "Flutter"), ("react-native", "React Native"),
    ("android", "Android (API level)"), ("ios", "iOS"),
    ("mysql", "MySQL"), ("postgresql", "PostgreSQL"), ("bootstrap", "Bootstrap"), ("tailwind", "Tailwind CSS"),
]
TECH_LABELS = dict(TECHNOLOGIES)

_num = re.compile(r"\d+")


def vtuple(v):
    """'8.2.10' -> (8, 2, 10); 'v1.2-beta' -> (1, 2)."""
    parts = []
    for p in str(v).strip().lstrip("vV=").split("."):
        m = _num.match(p)
        if not m:
            break
        parts.append(int(m.group()))
    return tuple(parts) or (0,)


def _cmp(a, b):
    n = max(len(a), len(b))
    a, b = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (a > b) - (a < b)


def _bump(t, idx):
    t = list(t) + [0] * (idx + 1 - len(t))
    t = t[: idx + 1]
    t[idx] += 1
    return tuple(t)


def _range_for(token):
    """Return list of (op, tuple) bounds for one constraint token."""
    token = token.strip()
    if token in ("", "*", "x", "X"):
        return []
    if token.startswith("^"):
        base = vtuple(token[1:])
        first_nonzero = next((i for i, x in enumerate(base) if x != 0), len(base) - 1)
        return [(">=", base), ("<", _bump(base, first_nonzero))]
    if token.startswith("~"):
        base = vtuple(token.lstrip("~>= "))
        idx = 0 if len(base) == 1 else len(base) - 2
        return [(">=", base), ("<", _bump(base, idx))]
    m = re.match(r"^(>=|<=|>|<|==|=|!=)?\s*v?([\d.xX*]+)", token)
    if not m:
        return []
    op, ver = m.group(1) or "", m.group(2)
    if any(c in ver for c in "xX*"):
        fixed = tuple(int(p) for p in ver.split(".") if p.isdigit())
        if not fixed:
            return []
        return [(">=", fixed), ("<", _bump(fixed, len(fixed) - 1))]
    if op in ("", "=", "=="):
        base = vtuple(ver)
        # "8.1" as an exact constraint means any 8.1.x
        return [(">=", base), ("<", _bump(base, len(base) - 1))] if len(base) < 3 else [("=", base)]
    return [(op, vtuple(ver))]


def satisfies(version, constraint):
    """True if `version` satisfies Composer/npm style `constraint`. Empty constraint = anything."""
    if not constraint or not str(constraint).strip():
        return True
    v = vtuple(version)
    for alt in re.split(r"\s*\|\|?\s*", str(constraint)):
        alt = alt.strip()
        if " - " in alt:  # hyphen range "6.4 - 6.6" (upper inclusive on the given precision)
            lo, hi = [x.strip() for x in alt.split(" - ", 1)]
            hi_t = vtuple(hi)
            bounds = [(">=", vtuple(lo)), ("<", _bump(hi_t, len(hi_t) - 1))]
        else:
            bounds = []
            for tok in re.split(r"[\s,]+", alt):
                bounds += _range_for(tok)
        ok = True
        for op, b in bounds:
            c = _cmp(v, b)
            if (op == ">=" and c < 0) or (op == ">" and c <= 0) or (op == "<" and c >= 0) or (op == "<=" and c > 0) \
                    or (op == "=" and c != 0) or (op == "!=" and c == 0):
                ok = False
                break
        if ok:
            return True
    return False


def check(product, technology, version):
    """Compare a buyer's version against the product's declared support. Returns dict with status/message."""
    rows = [r for r in product.compatibility.all() if r.technology == technology]
    label = TECH_LABELS.get(technology, technology)
    if not rows:
        return {"status": "unknown", "message": f"The author hasn't listed {label} support for this item."}
    r = rows[0]
    if not satisfies(version, r.constraint):
        return {"status": "incompatible", "message": f"Requires {label} {r.constraint} - {version} is not supported.", "row": r}
    if r.tested_up_to:
        tested = vtuple(r.tested_up_to)
        if _cmp(vtuple(version)[: len(tested)], tested) > 0:  # compare at the tested precision: 6.6.2 is "6.6"
            return {"status": "untested", "message": f"{label} {version} is newer than the latest tested version ({r.tested_up_to}). It may work, but isn't verified.", "row": r}
    return {"status": "compatible", "message": f"Works with {label} {version} (supports {r.constraint or 'all versions'}).", "row": r}


# --- Detection from uploaded packages -------------------------------------
def _wp_header(text, key):
    m = re.search(rf"^[ \t/*#@]*{re.escape(key)}\s*:\s*([^\r\n]+)", text, re.IGNORECASE | re.MULTILINE)
    return m.group(1).strip() if m else ""


def detect(pkg):
    """Return [{technology, constraint, tested_up_to, source}] from a apps.ai.package.Package."""
    found = {}

    def add(tech, constraint="", tested="", source=""):
        if tech not in found or (constraint and not found[tech]["constraint"]):
            found[tech] = {"technology": tech, "constraint": (constraint or "").strip()[:60], "tested_up_to": (tested or "").strip()[:20], "source": source}

    composer = pkg.json("composer.json")
    req = {**composer.get("require", {})} if isinstance(composer.get("require"), dict) else {}
    if "php" in req:
        add("php", req["php"], source="composer.json")
    for name, tech in (("laravel/framework", "laravel"), ("symfony/framework-bundle", "symfony"), ("codeigniter4/framework", "codeigniter")):
        if name in req:
            add(tech, req[name], source="composer.json")
    if "laravel/framework" not in req and pkg.find("artisan"):
        add("laravel", "", source="artisan")

    npm = pkg.json("package.json")
    deps = {**(npm.get("dependencies") or {}), **(npm.get("devDependencies") or {})} if isinstance(npm, dict) else {}
    if isinstance(npm.get("engines"), dict) and npm["engines"].get("node"):
        add("node", npm["engines"]["node"], source="package.json")
    elif npm:
        add("node", "", source="package.json")
    for name, tech in (("react", "react"), ("vue", "vue"), ("next", "nextjs"), ("@angular/core", "angular"), ("react-native", "react-native"),
                       ("bootstrap", "bootstrap"), ("tailwindcss", "tailwind")):
        if name in deps:
            add(tech, str(deps[name]), source="package.json")

    reqs = pkg.text("requirements.txt")
    for line in reqs.splitlines():
        m = re.match(r"^\s*(django|flask|fastapi)\s*([<>=!~^][^#;]*)?", line, re.IGNORECASE)
        if m:
            add(m.group(1).lower(), (m.group(2) or "").replace("==", "").strip(), source="requirements.txt")
    pyproject = pkg.text("pyproject.toml")
    m = re.search(r'requires-python\s*=\s*"([^"]+)"', pyproject)
    if m:
        add("python", m.group(1), source="pyproject.toml")
    elif reqs or pkg.find("manage.py"):
        add("python", "", source="requirements.txt")

    pubspec = pkg.text("pubspec.yaml")
    if pubspec:
        m = re.search(r"sdk:\s*['\"]?([^'\"\n]+)", pubspec)
        add("dart", m.group(1) if m else "", source="pubspec.yaml")
        m = re.search(r"^\s*flutter:\s*['\"]([^'\"\n]+)", pubspec, re.MULTILINE)
        add("flutter", m.group(1) if m else "", source="pubspec.yaml")

    # WordPress theme (style.css) or plugin (main PHP header / readme.txt)
    wp_sources = [pkg.text("style.css"), pkg.text("readme.txt")] + [t for p, t in pkg.texts.items() if p.endswith(".php") and p.count("/") <= 1][:10]
    for t in wp_sources:
        if not t or not re.search(r"(Theme Name|Plugin Name|Requires at least|Contributors)\s*:", t, re.IGNORECASE):
            continue
        req_wp, tested = _wp_header(t, "Requires at least"), _wp_header(t, "Tested up to")
        add("wordpress", f">={req_wp}" if req_wp else "", tested, source="WordPress header")
        if rp := _wp_header(t, "Requires PHP"):
            add("php", f">={rp}", source="WordPress header")
        if wc := _wp_header(t, "WC requires at least"):
            add("woocommerce", f">={wc}", _wp_header(t, "WC tested up to"), source="WordPress header")
    return list(found.values())
