"""Uploaded file security scanning.

1. ClamAV (if CLAMD_HOST is configured) via the clamd INSTREAM protocol.
2. Built-in heuristics: archive inspection (zip bombs, path traversal, executables,
   known webshell / backdoor signatures, obfuscation patterns).
3. Duplicate detection by SHA-256 across all vendors' files.
"""
import re
import socket
import struct
import zipfile

from django.conf import settings

SUSPICIOUS_PATTERNS = [
    (rb"eval\s*\(\s*base64_decode\s*\(", "PHP eval(base64_decode()) obfuscation"),
    (rb"eval\s*\(\s*gzinflate\s*\(", "PHP eval(gzinflate()) obfuscation"),
    (rb"assert\s*\(\s*\$_(POST|GET|REQUEST)", "PHP assert on user input (webshell)"),
    (rb"(shell_exec|passthru|system)\s*\(\s*\$_(GET|POST|REQUEST)", "Command execution from request input"),
    (rb"preg_replace\s*\(.*/e['\"]", "preg_replace /e modifier code execution"),
    (rb"c99shell|r57shell|WSO\s?[0-9.]+|b374k", "Known PHP webshell signature"),
    (rb"document\.write\(unescape\(", "Obfuscated JavaScript injection"),
    (rb"\\x[0-9a-f]{2}(\\x[0-9a-f]{2}){60,}", "Long hex-encoded payload"),
    (rb"(stratum\+tcp://|coinhive|cryptonight)", "Crypto-miner signature"),
    (rb"require\(['\"]child_process['\"]\)\.exec\(", "Node.js child_process exec"),
]
BLOCKED_EXTENSIONS = {"exe", "msi", "bat", "cmd", "scr", "com", "vbs", "ps1", "dll", "jar"}
MAX_RATIO = 200  # compression ratio indicating a zip bomb
MAX_SCAN_BYTES = 5 * 1024 * 1024


def clamav_scan(fileobj):
    if not settings.CLAMD_HOST:
        return None
    try:
        with socket.create_connection((settings.CLAMD_HOST, settings.CLAMD_PORT), timeout=60) as s:
            s.sendall(b"zINSTREAM\0")
            fileobj.seek(0)
            for chunk in iter(lambda: fileobj.read(1024 * 1024), b""):
                s.sendall(struct.pack("!L", len(chunk)) + chunk)
            s.sendall(struct.pack("!L", 0))
            reply = s.recv(4096).decode(errors="ignore").strip("\0 \n")
        fileobj.seek(0)
        return {"engine": "clamav", "result": reply, "infected": reply.endswith("FOUND")}
    except OSError as exc:
        return {"engine": "clamav", "error": str(exc)}


def _scan_bytes(data, name, findings):
    for pattern, label in SUSPICIOUS_PATTERNS:
        if re.search(pattern, data, re.IGNORECASE):
            findings.append({"file": name, "issue": label})


def heuristic_scan(fileobj, filename):
    findings = []
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in BLOCKED_EXTENSIONS:
        findings.append({"file": filename, "issue": f"Blocked executable type .{ext}", "severity": "high"})
    fileobj.seek(0)
    if zipfile.is_zipfile(fileobj):
        fileobj.seek(0)
        with zipfile.ZipFile(fileobj) as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                total_uncompressed += info.file_size
                n = info.filename
                if n.startswith("/") or ".." in n.split("/"):
                    findings.append({"file": n, "issue": "Path traversal entry in archive", "severity": "high"})
                inner_ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
                if inner_ext in BLOCKED_EXTENSIONS:
                    findings.append({"file": n, "issue": f"Executable .{inner_ext} inside archive", "severity": "medium"})
                if info.compress_size and info.file_size / max(info.compress_size, 1) > MAX_RATIO:
                    findings.append({"file": n, "issue": "Suspicious compression ratio (zip bomb)", "severity": "high"})
                    continue
                if inner_ext in {"php", "js", "py", "sh", "html", "htm", "phtml", "inc"} and info.file_size < MAX_SCAN_BYTES:
                    with zf.open(info) as fh:
                        _scan_bytes(fh.read(), n, findings)
            if total_uncompressed > 20 * 1024 * 1024 * 1024:
                findings.append({"file": filename, "issue": "Archive expands beyond 20 GB", "severity": "high"})
    else:
        fileobj.seek(0)
        _scan_bytes(fileobj.read(MAX_SCAN_BYTES), filename, findings)
    fileobj.seek(0)
    return findings


def scan_product_file(product_file):
    from .models import ProductFile

    report = {}
    with product_file.file.open("rb") as fh:
        clam = clamav_scan(fh)
        if clam:
            report["clamav"] = clam
        report["heuristics"] = heuristic_scan(fh, product_file.original_name)
    dupes = ProductFile.objects.filter(sha256=product_file.sha256).exclude(pk=product_file.pk).exclude(
        version__product__vendor=product_file.version.product.vendor
    )
    if product_file.sha256 and dupes.exists():
        report["duplicates"] = [{"product": d.version.product.title, "vendor": d.version.product.vendor.store_name, "id": d.version.product_id} for d in dupes[:5]]

    if clam and clam.get("infected"):
        status = ProductFile.ScanStatus.INFECTED
    elif any(f.get("severity") == "high" for f in report["heuristics"]) or report.get("duplicates"):
        status = ProductFile.ScanStatus.SUSPICIOUS
    elif report["heuristics"]:
        status = ProductFile.ScanStatus.SUSPICIOUS
    elif clam and clam.get("error"):
        status = ProductFile.ScanStatus.ERROR
    else:
        status = ProductFile.ScanStatus.CLEAN
    product_file.scan_status = status
    product_file.scan_report = report
    product_file.save(update_fields=["scan_status", "scan_report"])
    return status
