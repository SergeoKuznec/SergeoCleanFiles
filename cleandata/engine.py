"""Metadata-cleaning engine. No GUI, no network: everything runs locally.

Public API:
    collect(paths)                 -> [(abs_path, relative_name)]
    clean_one(src, rel, out_root)  -> Result
Original files are never modified: a cleaned COPY is written under out_root.
"""
from __future__ import annotations

import getpass
import io
import os
import re
import shutil
import socket
import struct
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- results

OK, WARN, SKIP, ERROR = "ok", "warn", "skip", "error"


@dataclass
class Result:
    src: Path
    rel: str
    status: str = OK
    message: str = ""
    notes: list[str] = field(default_factory=list)
    out: Path | None = None


class Unsupported(Exception):
    pass


# ---------------------------------------------------------------- format tables

OOXML = {".docx", ".docm", ".dotx", ".dotm", ".xlsx", ".xlsm", ".xltx", ".xltm",
         ".pptx", ".pptm", ".potx", ".potm", ".ppsx", ".ppsm"}
JPEG = {".jpg", ".jpeg", ".jpe"}
PNG = {".png"}
EXIFTOOL_EXTS = {".tif", ".tiff", ".webp", ".gif", ".heic", ".heif"}
TEXTLIKE = {".txt", ".csv", ".md", ".log", ".json", ".ini"}
IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}

UNSUPPORTED_HINTS = {
    ".doc": "Old binary Word format. Open it, Save As .docx, then clean the .docx.",
    ".xls": "Old binary Excel format. Open it, Save As .xlsx, then clean the .xlsx.",
    ".ppt": "Old binary PowerPoint format. Open it, Save As .pptx, then clean the .pptx.",
    ".dwg": "DWG is a closed binary format and cannot be fully cleaned outside AutoCAD. "
            "Use AutoCAD (clear Drawing Properties, PURGE, remove xrefs/paths) or export to PDF/DXF first.",
    ".rtf": "RTF stores author data in its header; convert to .docx first.",
    ".zip": "Archives are not opened. Unpack them and drop the files instead.",
}


# ---------------------------------------------------------------- identifiers & scanning

def _local_identifiers() -> set[str]:
    vals = [os.environ.get(k) for k in ("USERNAME", "USER", "COMPUTERNAME", "USERDOMAIN", "USERDNSDOMAIN")]
    try:
        vals.append(getpass.getuser())
    except Exception:
        pass
    vals.append(socket.gethostname().split(".")[0])
    return {v for v in vals if v and len(v) >= 3}


PATH_RES = [
    re.compile(rb"[A-Za-z]:\\+(?:Users|Documents and Settings|Windows)\\[^\"<>\r\n]{0,120}", re.I),
    re.compile(rb"\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+"),
    re.compile(rb"/Users/[A-Za-z0-9_.-]+/"),
    re.compile(rb"file:///[^\"<>\s]{0,120}", re.I),
]


def _find_idents(data: bytes, idents: set[str], where: str, out: list[str]) -> None:
    low = data.lower()
    for ident in idents:
        v = ident.lower()
        if v.encode("utf-8", "ignore") in low or v.encode("utf-16le", "ignore") in low:
            out.append(f"'{ident}' still present in {where}")
    for rx in PATH_RES:
        m = rx.search(data)
        if m:
            out.append(f"path-like text in {where}: {m.group(0)[:60].decode('utf-8', 'replace')}")
            break


def _text_values(xml: bytes, tags: tuple[str, ...]) -> set[str]:
    vals = set()
    for t in tags:
        for m in re.finditer(rb"<(?:\w+:)?" + t.encode() + rb"[^>]*>([^<]+)<", xml):
            s = m.group(1).decode("utf-8", "ignore").strip()
            if len(s) >= 3:
                vals.add(s)
    return vals


# ---------------------------------------------------------------- JPEG

_EXIF_MIN = None


def _minimal_exif(orientation: int) -> bytes:
    body = b"Exif\x00\x00" + b"MM\x00*\x00\x00\x00\x08" + struct.pack(">H", 1) \
        + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00\x00\x00\x00"
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def _exif_orientation(seg: bytes) -> int:
    t = seg[10:]  # after marker(2) + length(2) + "Exif\0\0"(6)
    if len(t) < 8 or t[:2] not in (b"MM", b"II"):
        return 1
    e = ">" if t[:2] == b"MM" else "<"
    try:
        off = struct.unpack(e + "I", t[4:8])[0]
        n = struct.unpack(e + "H", t[off:off + 2])[0]
        for i in range(n):
            ent = t[off + 2 + 12 * i: off + 14 + 12 * i]
            if len(ent) == 12 and struct.unpack(e + "H", ent[:2])[0] == 0x0112:
                return struct.unpack(e + "H", ent[8:10])[0]
    except struct.error:
        pass
    return 1


def clean_jpeg(d: bytes) -> bytes:
    """Lossless: drops EXIF/XMP/IPTC/comments/thumbnails/trailing data; no re-encoding."""
    if d[:2] != b"\xff\xd8":
        raise Unsupported("not a valid JPEG")
    n, i, orient = len(d), 2, 1
    parts: list[bytes] = []
    while i < n - 1:
        if d[i] != 0xFF:
            i += 1
            continue
        m = d[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m == 0xD9:
            break
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            parts.append(d[i:i + 2])
            i += 2
            continue
        ln = struct.unpack(">H", d[i + 2:i + 4])[0]
        seg = d[i:i + 2 + ln]
        i += 2 + ln
        if m == 0xE1 and seg[4:10] == b"Exif\x00\x00":
            orient = _exif_orientation(seg)
        elif m in (0xE0, 0xEE) or (m == 0xE2 and seg[4:16] == b"ICC_PROFILE\x00"):
            parts.append(seg)  # JFIF, Adobe colour flag, ICC colour profile
        elif 0xE0 <= m <= 0xEF or m == 0xFE:
            pass  # EXIF/XMP/IPTC/MPF/comments
        else:
            parts.append(seg)
        if m == 0xDA:
            j = i
            while j < n - 1:
                if d[j] == 0xFF and d[j + 1] not in (0x00, 0xFF) and not 0xD0 <= d[j + 1] <= 0xD7:
                    break
                j += 1
            parts.append(d[i:j])
            i = j
    if orient not in (1, 0) and 1 <= orient <= 8:  # keep display rotation only
        parts.insert(1 if parts and parts[0][:2] == b"\xff\xe0" else 0, _minimal_exif(orient))
    return b"\xff\xd8" + b"".join(parts) + b"\xff\xd9"


def verify_jpeg(d: bytes, where: str) -> list[str]:
    bad, i, n = [], 2, len(d)
    while i < n - 3:
        if d[i] != 0xFF or d[i + 1] in (0x00, 0xFF) or 0xD0 <= d[i + 1] <= 0xD8 or d[i + 1] == 0x01:
            i += 1
            continue
        m = d[i + 1]
        if m == 0xD9:
            break
        ln = struct.unpack(">H", d[i + 2:i + 4])[0]
        seg = d[i:i + 2 + ln]
        if m == 0xE1 and seg[4:10] == b"Exif\x00\x00":
            if len(seg) > len(_minimal_exif(1)):  # only the orientation tag is allowed
                bad.append(f"EXIF data left in {where}")
        elif m == 0xE1 or m == 0xED or m == 0xFE:
            bad.append(f"metadata segment {m:#x} left in {where}")
        i += 2 + ln
    if b"GPSLatitude" in d or b"http://ns.adobe.com/xap" in d:
        bad.append(f"GPS/XMP text left in {where}")
    return bad


# ---------------------------------------------------------------- PNG

_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP",
             b"sBIT", b"pHYs", b"bKGD", b"acTL", b"fcTL", b"fdAT"}
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_chunks(d: bytes):
    i = 8
    while i + 8 <= len(d):
        ln = struct.unpack(">I", d[i:i + 4])[0]
        yield d[i + 4:i + 8], d[i:i + 12 + ln]
        i += 12 + ln


def clean_png(d: bytes) -> bytes:
    if d[:8] != _PNG_SIG:
        raise Unsupported("not a valid PNG")
    out = bytearray(_PNG_SIG)
    for typ, chunk in _png_chunks(d):
        if typ in _PNG_KEEP:
            out += chunk
        if typ == b"IEND":
            break
    return bytes(out)


def verify_png(d: bytes, where: str) -> list[str]:
    return [f"PNG chunk {t.decode('latin1')} left in {where}" for t, _ in _png_chunks(d)
            if t not in _PNG_KEEP]


# ---------------------------------------------------------------- OOXML (docx / xlsx / pptx)

_XMLH = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
BLANK = {
    "docProps/core.xml": _XMLH + b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>',
    "docProps/app.xml": _XMLH + b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"/>',
    "docProps/custom.xml": _XMLH + b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"/>',
}
DROP_RE = re.compile(r"^(docProps/thumbnail\.\w+|word/people\.xml)$")

SCRUBS: list[tuple[re.Pattern, bytes]] = [
    (re.compile(rb"<w:rsids>.*?</w:rsids>", re.S), b""),
    (re.compile(rb'\sw:rsid\w*="[^"]*"'), b""),
    (re.compile(rb'\b(w:author|w:initials)="[^"]*"'), rb'\1="Author"'),
    (re.compile(rb'\sw:date="[^"]*"'), b""),
    (re.compile(rb"<x15ac:absPath[^>]*/>"), b""),
    (re.compile(rb"<author>[^<]*</author>"), b"<author>Author</author>"),
    (re.compile(rb'(<p:cmAuthor\b[^>]*?\b)(name|initials)="[^"]*"'), rb'\1\2="Author"'),
    (re.compile(rb'\b(displayName|userId)="[^"]*"'), rb'\1="Author"'),
]

_REL_RE = re.compile(rb"<Relationship\b[^>]*/>")
_EXT_PATH_RE = re.compile(rb'Target="(file:[^"]*|[A-Za-z]:\\[^"]*|\\\\[^"]*|/Users/[^"]*)"[^>]*TargetMode="External"|'
                          rb'TargetMode="External"[^>]*Target="(file:[^"]*|[A-Za-z]:\\[^"]*|\\\\[^"]*|/Users/[^"]*)"')


def _clean_rels(data: bytes, dropped: set[str]) -> bytes:
    def keep(m: re.Match) -> bytes:
        t = re.search(rb'Target="([^"]*)"', m.group(0))
        if t and t.group(1).decode("utf-8", "ignore").lstrip("/").split("/")[-1] in dropped:
            return b""
        return m.group(0)
    return _REL_RE.sub(keep, data)


def _clean_content_types(data: bytes, dropped_full: set[str]) -> bytes:
    def keep(m: re.Match) -> bytes:
        p = re.search(rb'PartName="/([^"]*)"', m.group(0))
        return b"" if p and p.group(1).decode() in dropped_full else m.group(0)
    return re.sub(rb"<Override\b[^>]*/>", keep, data)


def clean_ooxml(src: Path, dst: Path, notes: list[str]) -> set[str]:
    """Returns the set of identifiers that were present in the source metadata."""
    seen: set[str] = set()
    with zipfile.ZipFile(src) as zin:
        infos = zin.infolist()
        names = {i.filename for i in infos}
        dropped_full = {n for n in names if DROP_RE.match(n)}
        dropped_base = {n.split("/")[-1] for n in dropped_full}
        has_comments = has_tracked = has_embed = has_macro = False
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in infos:
                name = info.filename
                if name in dropped_full:
                    continue
                data = zin.read(name)
                if name in ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"):
                    seen |= _text_values(data, ("creator", "lastModifiedBy", "Company", "Manager", "Author"))
                    data = BLANK[name]
                elif name.endswith(".rels"):
                    data = _clean_rels(data, dropped_base)
                    if _EXT_PATH_RE.search(data):
                        notes.append(f"links to local/network files in {name} (remove the links manually)")
                elif name == "[Content_Types].xml":
                    data = _clean_content_types(data, dropped_full)
                elif name.endswith(".xml"):
                    if name == "word/document.xml" and (b"<w:ins " in data or b"<w:del " in data):
                        has_tracked = True
                    if "comments" in name.lower() or "threadedComment" in name:
                        has_comments = True
                    for rx, rep in SCRUBS:
                        data = rx.sub(rep, data)
                elif "/media/" in name and name.lower().endswith((".jpg", ".jpeg")):
                    try:
                        data = clean_jpeg(data)
                    except Exception:
                        notes.append(f"could not clean embedded image {name}")
                elif "/media/" in name and name.lower().endswith(".png"):
                    try:
                        data = clean_png(data)
                    except Exception:
                        notes.append(f"could not clean embedded image {name}")
                if "/embeddings/" in name:
                    has_embed = True
                if name.endswith("vbaProject.bin"):
                    has_macro = True
                zi = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.create_system = 0
                zout.writestr(zi, data)
    if has_tracked or has_comments:
        notes.append("contains comments/tracked changes: authors were anonymised but the text remains - review before sending")
    if has_embed:
        notes.append("contains embedded objects, which may carry their own metadata")
    if has_macro:
        notes.append("contains macros (VBA); they were not modified")
    return seen


def verify_ooxml(path: Path, idents: set[str]) -> list[str]:
    bad: list[str] = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            data = z.read(name)
            if name in BLANK and data != BLANK[name]:
                bad.append(f"{name} is not empty")
            if DROP_RE.match(name):
                bad.append(f"{name} still in the file")
            if "/media/" in name and name.lower().endswith((".jpg", ".jpeg")):
                bad += verify_jpeg(data, name)
            elif "/media/" in name and name.lower().endswith(".png"):
                bad += verify_png(data, name)
            elif name.endswith((".xml", ".rels")):
                _find_idents(data, idents, name, bad)
                if re.search(rb"w:rsid\w*=|<x15ac:absPath", data):
                    bad.append(f"edit-history markers left in {name}")
    return bad


# ---------------------------------------------------------------- PDF

def clean_pdf(src: Path, dst: Path, notes: list[str]) -> set[str]:
    import pikepdf
    seen: set[str] = set()
    try:
        pdf = pikepdf.open(src)
    except pikepdf.PasswordError:
        raise Unsupported("password-protected PDF: remove the password first")
    with pdf:
        if "/Info" in pdf.trailer:
            info = pdf.trailer["/Info"]
            for k in ("/Author", "/Creator"):
                if k in info:
                    seen.add(str(info[k]))
            del pdf.trailer["/Info"]
        for key in ("/Metadata", "/PieceInfo", "/Perms"):
            if key in pdf.Root:
                del pdf.Root[key]
        for obj in pdf.objects:
            try:
                if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
                    for key in ("/Metadata", "/PieceInfo"):
                        if key in obj:
                            del obj[key]
            except Exception:
                pass
        for page in pdf.pages:
            for annot in page.obj.get("/Annots", []):
                for key in ("/T", "/M", "/CreationDate"):
                    if key in annot:
                        del annot[key]
        if "/Names" in pdf.Root and "/EmbeddedFiles" in pdf.Root.Names:
            notes.append("contains embedded file attachments (not cleaned; remove them)")
        af = pdf.Root.get("/AcroForm")
        if af is not None and "/SigFlags" in af:
            notes.append("had digital signatures: they are invalid in the cleaned copy")
        pdf.save(dst, linearize=False, deterministic_id=True)
    return {s for s in seen if len(s) >= 3}


def verify_pdf(path: Path, idents: set[str]) -> list[str]:
    import pikepdf
    bad: list[str] = []
    with pikepdf.open(path) as pdf:
        if "/Info" in pdf.trailer and len(pdf.trailer["/Info"].keys()):
            bad.append("document Info dictionary is not empty")
        if "/Metadata" in pdf.Root:
            bad.append("XMP metadata stream still present")
        for i, page in enumerate(pdf.pages, 1):
            for annot in page.obj.get("/Annots", []):
                if "/T" in annot:
                    bad.append(f"annotation author on page {i}")
    _find_idents(path.read_bytes(), idents, "file", bad)
    return bad


# ---------------------------------------------------------------- DXF (AutoCAD text exchange)

_DXF_VARS = {"$LASTSAVEDBY", "$PROJECTNAME", "$HYPERLINKBASE", "$FINGERPRINTGUID", "$VERSIONGUID"}


def clean_dxf(src: Path, dst: Path, notes: list[str]) -> set[str]:
    raw = src.read_bytes()
    enc = "utf-8"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        enc, text = "cp1252", raw.decode("cp1252", "replace")
    lines = text.splitlines(keepends=True)
    seen: set[str] = set()
    i = 0
    while i < len(lines) - 3:
        if lines[i].strip() == "9" and lines[i + 1].strip() in _DXF_VARS:
            val = lines[i + 3]
            body = val.rstrip("\r\n")
            if body.strip():
                seen.add(body.strip())
            lines[i + 3] = val[len(body):]  # keep only the line ending: value becomes empty
            i += 4
        else:
            i += 1
    dst.write_bytes("".join(lines).encode(enc, "replace"))
    notes.append("DXF: header author/project/GUID fields cleared; layer names, text and xref paths inside the drawing are content and were not changed")
    return {s for s in seen if len(s) >= 3}


# ---------------------------------------------------------------- exiftool fallback

def _exiftool() -> str | None:
    here = Path(__file__).resolve().parent.parent / "bin"
    for cand in (here / "exiftool", here / "exiftool.exe"):
        if cand.exists():
            return str(cand)
    return shutil.which("exiftool")


def clean_with_exiftool(src: Path, dst: Path, notes: list[str]) -> set[str]:
    tool = _exiftool()
    if not tool:
        raise Unsupported("needs ExifTool (not installed). Install it or place it in the 'bin' folder")
    r = subprocess.run([tool, "-all=", "-o", str(dst), str(src)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not dst.exists():
        raise RuntimeError((r.stderr or r.stdout).strip()[:200])
    return set()


# ---------------------------------------------------------------- orchestration

def collect(paths) -> list[tuple[Path, str]]:
    items: list[tuple[Path, str]] = []
    used: set[str] = set()

    def add(p: Path, rel: str):
        if p.name in IGNORED_NAMES or p.name.startswith("~$") or p.name.startswith("."):
            return
        base, n = rel, 2
        while rel.lower() in used:
            q = Path(base)
            rel = str(q.with_name(f"{q.stem} ({n}){q.suffix}"))
            n += 1
        used.add(rel.lower())
        items.append((p, rel))

    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file():
                    add(f, str(Path(p.name) / f.relative_to(p)))
        elif p.is_file():
            add(p, p.name)
    return items


def clean_one(src: Path, rel: str, out_root: Path) -> Result:
    res = Result(src=src, rel=rel)
    ext = src.suffix.lower()
    dst = out_root / rel
    try:
        if ext in UNSUPPORTED_HINTS:
            raise Unsupported(UNSUPPORTED_HINTS[ext])
        dst.parent.mkdir(parents=True, exist_ok=True)
        idents = _local_identifiers()
        findings: list[str] = []
        if ext in OOXML:
            idents |= clean_ooxml(src, dst, res.notes)
            findings = verify_ooxml(dst, idents)
        elif ext == ".pdf":
            idents |= clean_pdf(src, dst, res.notes)
            findings = verify_pdf(dst, idents)
        elif ext in JPEG:
            dst.write_bytes(clean_jpeg(src.read_bytes()))
            findings = verify_jpeg(dst.read_bytes(), "image")
        elif ext in PNG:
            dst.write_bytes(clean_png(src.read_bytes()))
            findings = verify_png(dst.read_bytes(), "image")
        elif ext == ".dxf":
            idents |= clean_dxf(src, dst, res.notes)
            _find_idents(dst.read_bytes(), idents, "file", findings)
        elif ext in EXIFTOOL_EXTS:
            idents |= clean_with_exiftool(src, dst, res.notes)
            _find_idents(dst.read_bytes(), idents, "file", findings)
        elif ext in TEXTLIKE:
            shutil.copyfile(src, dst)
            res.notes.append("plain text has no hidden metadata; copied as is (the text itself is not checked)")
            _find_idents(dst.read_bytes(), idents, "text", findings)
        else:
            raise Unsupported(f"format {ext or '(no extension)'} is not supported - not exported")
        res.out = dst
        res.message = "cleaned and verified"
        if findings or res.notes:
            res.status = WARN
            res.notes = findings + res.notes
            res.message = "cleaned, but check the notes" if not findings else "cleaned, but something remains"
    except Unsupported as e:
        res.status, res.message, res.out = SKIP, str(e), None
        dst.unlink(missing_ok=True)
    except Exception as e:  # corrupt file etc.
        res.status, res.message, res.out = ERROR, f"{type(e).__name__}: {e}", None
        dst.unlink(missing_ok=True)
    return res
