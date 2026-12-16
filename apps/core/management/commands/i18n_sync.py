"""Extract {% trans %} strings from templates into locale/<lang>/LC_MESSAGES/django.po and compile .mo files.

Works without GNU gettext (uses polib), so it runs on Windows too.

    python manage.py i18n_sync              # extract + compile all non-English languages
    python manage.py i18n_sync --compile    # only compile existing .po files
"""
import re
from pathlib import Path

import polib
from django.conf import settings
from django.core.management.base import BaseCommand

TRANS_RE = re.compile(r"""\{%\s*(?:trans|translate)\s+(?P<q>["'])(?P<msg>.+?)(?P=q)(?:\s+as\s+\w+)?\s*%\}""", re.S)


class Command(BaseCommand):
    help = "Extract template strings into .po files and compile .mo files (polib based)"

    def add_arguments(self, parser):
        parser.add_argument("--compile", action="store_true", help="Only compile existing .po files")

    def handle(self, *args, **opts):
        base = Path(settings.LOCALE_PATHS[0])
        langs = [code for code, _ in settings.LANGUAGES if code != "en"]
        msgids = set()
        if not opts["compile"]:
            for tpl_dir in settings.TEMPLATES[0]["DIRS"]:
                for path in Path(tpl_dir).rglob("*.html"):
                    for m in TRANS_RE.finditer(path.read_text(encoding="utf-8")):
                        msgids.add(m.group("msg"))
        for lang in langs:
            po_path = base / lang / "LC_MESSAGES" / "django.po"
            po_path.parent.mkdir(parents=True, exist_ok=True)
            po = polib.pofile(str(po_path)) if po_path.exists() else polib.POFile()
            po.metadata = {"Project-Id-Version": "Codexa", "Language": lang, "MIME-Version": "1.0",
                           "Content-Type": "text/plain; charset=UTF-8", "Content-Transfer-Encoding": "8bit"}
            existing = {e.msgid for e in po}
            added = 0
            for msg in sorted(msgids - existing):
                po.append(polib.POEntry(msgid=msg, msgstr=""))
                added += 1
            if msgids:
                for e in po:
                    e.obsolete = e.msgid not in msgids
            po.save(str(po_path))
            po.save_as_mofile(str(po_path.with_suffix(".mo")))
            done = sum(1 for e in po if e.msgstr and not e.obsolete)
            total = sum(1 for e in po if not e.obsolete)
            self.stdout.write(f"{lang}: {done}/{total} translated (+{added} new) → {po_path.with_suffix('.mo')}")
