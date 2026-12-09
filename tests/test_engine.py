"""Builds dirty sample files, cleans them, checks nothing personal remains.
Run: .venv/bin/python tests/test_engine.py   (samples are written to tests/samples)"""
import getpass, io, sys, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cleandata import engine

S = Path(__file__).parent / "samples"
OUT = Path(__file__).parent / "out"
S.mkdir(exist_ok=True)
import shutil; shutil.rmtree(OUT, ignore_errors=True)
NAME = "Ivan Petrov"


def make():
    import docx, openpyxl, pptx, pikepdf
    from PIL import Image
    d = docx.Document(); d.add_paragraph("Hello"); d.core_properties.author = NAME
    d.core_properties.last_modified_by = NAME; d.core_properties.comments = "C:\\Users\\ipetrov\\x.docx"
    d.save(S / "a.docx")
    w = openpyxl.Workbook(); w.properties.creator = NAME; w.properties.lastModifiedBy = NAME
    w.properties.title = "secret"; w.save(S / "a.xlsx")
    p = pptx.Presentation(); p.core_properties.author = NAME; p.core_properties.last_modified_by = NAME
    p.slides.add_slide(p.slide_layouts[0]); p.save(S / "a.pptx")
    pdf = pikepdf.new(); pdf.add_blank_page()
    pdf.docinfo["/Author"] = NAME; pdf.docinfo["/Creator"] = "Word " + getpass.getuser()
    with pdf.open_metadata() as m:
        m["dc:creator"] = [NAME]
    pdf.save(S / "a.pdf")
    im = Image.new("RGB", (40, 30), "red")
    ex = Image.Exif(); ex[0x010F] = "Canon"; ex[0x0112] = 6; ex[0x013B] = NAME
    ex.get_ifd(0x8825)[1] = "N"; ex.get_ifd(0x8825)[2] = (56.9, 24.1, 0.0)
    im.save(S / "a.jpg", exif=ex)
    from PIL.PngImagePlugin import PngInfo
    pi = PngInfo(); pi.add_text("Author", NAME); pi.add_text("Comment", "C:\\Users\\ipetrov\\")
    im.save(S / "a.png", pnginfo=pi)
    (S / "a.dxf").write_text("  0\nSECTION\n  2\nHEADER\n  9\n$LASTSAVEDBY\n  1\nipetrov\n  9\n$ACADVER\n  1\nAC1027\n  0\nENDSEC\n  0\nEOF\n")
    (S / "a.dwg").write_bytes(b"AC1027junk")
    (S / "a.doc").write_bytes(b"junk")
    (S / "a.xyz").write_bytes(b"junk")


def main():
    make()
    fails = 0
    for f in sorted(S.iterdir()):
        r = engine.clean_one(f, f.name, OUT)
        print(f"{r.status:5} {f.name:8} {r.message}")
        for n in r.notes:
            print("        ·", n)
        if r.out:
            data = r.out.read_bytes()
            blob = data
            if f.suffix in engine.OOXML:
                z = zipfile.ZipFile(r.out); blob = b"".join(z.read(n) for n in z.namelist())
            for needle in (NAME.encode(), b"ipetrov", b"Canon", b"GPS", b"secret"):
                if needle in blob:
                    print("   !!! LEAK:", needle, "in", f.name); fails += 1
    # integrity: cleaned files must still open
    import docx, openpyxl, pptx, pikepdf
    from PIL import Image
    docx.Document(OUT / "a.docx"); openpyxl.load_workbook(OUT / "a.xlsx"); pptx.Presentation(OUT / "a.pptx")
    pikepdf.open(OUT / "a.pdf"); im = Image.open(OUT / "a.jpg"); im.load(); Image.open(OUT / "a.png").load()
    print("jpeg size", im.size, "exif keys", dict(im.getexif()))
    print("FAIL" if fails else "ALL CLEAN", fails)


main()
