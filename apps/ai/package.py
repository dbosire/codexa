"""Read an uploaded product package (ZIP) safely: file tree, manifests, READMEs, source samples."""
import json
import re
import zipfile

TEXT_EXT = {"php", "js", "mjs", "cjs", "ts", "tsx", "jsx", "py", "rb", "go", "java", "kt", "dart", "swift", "cs", "vue", "svelte",
            "html", "htm", "css", "scss", "json", "yml", "yaml", "toml", "ini", "env", "md", "txt", "xml", "sql", "sh", "lock"}
MANIFESTS = {"composer.json", "composer.lock", "package.json", "package-lock.json", "requirements.txt", "pyproject.toml",
             "pubspec.yaml", "go.mod", "Gemfile", "Gemfile.lock", "style.css", "readme.txt", "Dockerfile", "docker-compose.yml",
             ".env.example", "manage.py", "artisan", "app.json"}
SKIP_DIRS = ("node_modules/", "vendor/", ".git/", "__pycache__/", "dist/", "build/", ".next/", "venv/", ".venv/")
LANG_BY_EXT = {"php": "PHP", "js": "JavaScript", "mjs": "JavaScript", "cjs": "JavaScript", "ts": "TypeScript", "tsx": "TypeScript",
               "jsx": "JavaScript", "py": "Python", "rb": "Ruby", "go": "Go", "java": "Java", "kt": "Kotlin", "dart": "Dart",
               "swift": "Swift", "cs": "C#", "vue": "Vue", "svelte": "Svelte", "css": "CSS", "scss": "SCSS", "html": "HTML", "sql": "SQL"}
MAX_READ = 400_000


class Package:
    def __init__(self, fileobj, name="package.zip"):
        self.name = name
        self.files = {}      # path -> size
        self.texts = {}      # path -> decoded text (manifests, readmes, source sample)
        self.is_zip = False
        fileobj.seek(0)
        if zipfile.is_zipfile(fileobj):
            fileobj.seek(0)
            self.is_zip = True
            with zipfile.ZipFile(fileobj) as zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                for i in infos:
                    self.files[i.filename] = i.file_size
                for i in infos:
                    n = i.filename
                    base = n.rsplit("/", 1)[-1]
                    ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
                    if any(s in n for s in SKIP_DIRS) and base not in ("composer.lock", "package-lock.json"):
                        continue
                    if i.file_size > MAX_READ or ".." in n.split("/"):
                        continue
                    if base in MANIFESTS or base.lower().startswith("readme") or ext in TEXT_EXT:
                        try:
                            self.texts[n] = zf.read(i).decode("utf-8", errors="replace")
                        except (zipfile.BadZipFile, OSError, RuntimeError):
                            pass
        fileobj.seek(0)

    # ------------------------------------------------------------------
    def find(self, basename):
        """Shallowest file with this basename (avoids picking up nested vendor copies)."""
        hits = [p for p in self.texts if p.rsplit("/", 1)[-1] == basename and not any(s in p for s in SKIP_DIRS)]
        return min(hits, key=lambda p: p.count("/")) if hits else None

    def text(self, basename):
        p = self.find(basename)
        return self.texts.get(p, "") if p else ""

    def json(self, basename):
        try:
            return json.loads(self.text(basename) or "{}")
        except ValueError:
            return {}

    def readme(self):
        for p in sorted(self.texts, key=lambda x: x.count("/")):
            if p.rsplit("/", 1)[-1].lower().startswith("readme"):
                return self.texts[p]
        return ""

    def tree(self, limit=300):
        paths = [p for p in sorted(self.files) if not any(s in p for s in SKIP_DIRS)]
        out = "\n".join(paths[:limit])
        if len(paths) > limit:
            out += f"\n… and {len(paths) - limit} more files"
        return out

    def source_files(self):
        return {p: t for p, t in self.texts.items() if p.rsplit(".", 1)[-1].lower() in LANG_BY_EXT and not any(s in p for s in SKIP_DIRS)}

    def metrics(self):
        langs, loc = {}, 0
        for p, t in self.source_files().items():
            lang = LANG_BY_EXT[p.rsplit(".", 1)[-1].lower()]
            lines = t.count("\n") + 1
            langs[lang] = langs.get(lang, 0) + lines
            loc += lines
        paths = [p.lower() for p in self.files]

        def any_path(pattern):
            rx = re.compile(pattern)
            return any(rx.search(p) for p in paths)

        return {
            "files": len(self.files),
            "source_files": len(self.source_files()),
            "lines_of_code": loc,
            "languages": dict(sorted(langs.items(), key=lambda kv: -kv[1])),
            "has_readme": bool(self.readme()),
            "has_license": any_path(r"(^|/)(license|licence|copying)(\.[a-z]+)?$"),
            "has_tests": any_path(r"(^|/)(tests?|spec|__tests__)/|_test\.|\.test\.|\.spec\.|(^|/)test_[a-z]"),
            "has_docs": any_path(r"(^|/)docs?(umentation)?/"),
            "has_env_file": any(p.rsplit("/", 1)[-1] == ".env" for p in self.files),
            "has_lockfile": any(p.rsplit("/", 1)[-1] in ("composer.lock", "package-lock.json", "yarn.lock", "poetry.lock", "pubspec.lock") for p in self.files),
            "bundled_dependencies": any(p.startswith(("vendor/", "node_modules/")) or "/vendor/" in p or "/node_modules/" in p for p in self.files),
        }

    def context_for_ai(self, budget=45_000):
        """Compact, prioritised view of the package for prompts."""
        parts = [f"File tree:\n{self.tree()}"]
        used = len(parts[0])
        priority = [self.find(m) for m in ("README.md", "readme.txt", "composer.json", "package.json", "requirements.txt", "pyproject.toml",
                                            "pubspec.yaml", "style.css", ".env.example", "Dockerfile", "docker-compose.yml")]
        for p in [x for x in priority if x]:
            chunk = f"\n--- {p} ---\n{self.texts[p][:6000]}"
            if used + len(chunk) > budget:
                break
            parts.append(chunk)
            used += len(chunk)
        return "".join(parts)
