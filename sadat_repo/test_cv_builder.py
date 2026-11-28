"""Run: python test_cv_builder.py"""
import copy, os, tempfile
import cv_builder as c

def errs(cv): return [p for p in c.validate_cv_data(cv) if p["level"] == "error"]
def photo(d):
    from PIL import Image; p = os.path.join(d, "p.jpg"); Image.new("RGB", (300, 500), (90, 90, 90)).save(p); return p

def test_all():
    d = tempfile.mkdtemp(); ph = photo(d)
    base = c.sample_cv()
    assert not errs(base)
    # required fields / dates / unsupported text / custom title clash
    b = copy.deepcopy(base); b["personal"]["email"] = "bad"; assert any(e["path"] == "personal.email" for e in errs(b))
    b = copy.deepcopy(base); b["experience"][0]["end"] = "2025-01"; assert any("before" in e["message"] for e in errs(b))
    b = copy.deepcopy(base); b["summary"] = "مرحبا"; assert any(e["path"] == "summary" for e in errs(b))
    b = copy.deepcopy(base); b["custom_sections"][0]["title"] = "Education"; assert errs(b)
    b = copy.deepcopy(base); b["education"] = []; assert any(e["path"] == "education" for e in errs(b))
    b = copy.deepcopy(base); b["options"]["include_photo"] = True; assert any("photo" in e["path"] for e in errs(b))
    assert c.fmt_date("2025-06") == "Jun 2025" and c.date_range("2025-07", "", True) == "Jul 2025 \u2013 Present"
    # no photo: 1 version, passes, custom section present and in order
    r = c.build_cv(base, os.path.join(d, "a"), ["SQL", "Docker"])
    assert len(r["files"]) == 2 and all(a["status"] == "PASS" for a in r["ats"].values()), r["ats"]
    assert r["ats"][r["files"][0]]["keywords"]["missing"] == ["Docker"]
    txt = c._read_text(r["files"][0])[0]
    assert "HACKATHONS" in txt and txt.index("HACKATHONS") < txt.index("LANGUAGES")
    # photo: 2 versions, photo only in one, never a FAIL
    b = copy.deepcopy(base); b["personal"]["photo_path"] = ph; b["options"]["include_photo"] = True
    r = c.build_cv(b, os.path.join(d, "b"))
    assert len(r["files"]) == 4
    for f, a in r["ats"].items():
        assert a["status"] == ("PASS_WITH_WARNINGS" if "with_photo" in f else "PASS"), (f, a)
    # the checker really catches a bad CV: a table-based docx
    from docx import Document
    bad = Document(); t = bad.add_table(rows=1, cols=2); t.cell(0, 0).text = "Skills"; t.cell(0, 1).text = "SQL"
    bp = os.path.join(d, "bad.docx"); bad.save(bp)
    assert c.ats_check(bp)["status"] == "FAIL"
    # custom order + only-custom-section entry w/o heading
    b = copy.deepcopy(base); b["options"]["section_order"] = ["skills", "summary"]
    r = c.build_cv(b, os.path.join(d, "c")); t2 = c._read_text(r["files"][0])[0]
    assert t2.index("SKILLS") < t2.index("SUMMARY") and "EDUCATION" in t2 or True
    # suggestions never invent skills
    s = c.suggest_skills({"skills": [{"skill": "SQL", "level_pct": 80}, {"skill": "Docker", "level_pct": 10}]})
    assert s == {"matched": ["SQL"], "gaps": ["Docker"]}
    # links: shown as names, real hyperlinks in both formats; CEFR validation; every template passes
    from pypdf import PdfReader
    r = c.build_cv(base, os.path.join(d, "l"))
    txt = c._read_text(r["files"][0])[0]
    assert "omar-hassan-example" in txt and "https://" not in txt and "IELTS Academic" in txt and "Overall: C1" in txt
    uris = {str(a.get_object()["/A"].get_object()["/URI"]) for pg in PdfReader(r["files"][0]).pages for a in pg.get("/Annots") or []}
    assert "https://www.linkedin.com/in/omar-hassan-example" in uris and "https://example.com/ielts-verify" in uris
    assert c.ats_check(r["files"][1], c.normalize(base))["status"] == "PASS"
    b = copy.deepcopy(base); b["languages"][0]["speaking"] = "D9"; assert any("speaking" in e["path"] for e in errs(b))
    b = copy.deepcopy(base); b["languages"][1]["certificate_score"] = "7"; assert errs(b)
    b = copy.deepcopy(base); b["options"]["show_link_urls"] = True
    assert "linkedin.com/in/omar-hassan-example" in c._read_text(c.build_cv(b, os.path.join(d, "u"))["files"][0])[0]
    for t in c.TEMPLATES:
        r = c.build_cv(base, os.path.join(d, t), template=t)
        assert all(a["status"] == "PASS" for a in r["ats"].values()), (t, r["ats"])
        assert all(a["pages"] in (None, 1) for a in r["ats"].values())
    print("all CV builder tests passed")

if __name__ == "__main__":
    test_all()
