from pathlib import Path

import pytest

from lwpx900 import px900

APP_JOB = Path(__file__).resolve().parent / "fixtures" / "app_job_correct_5980.bin"


def app_columns():
    body = APP_JOB.read_bytes()[71:-7]
    return [[d for d in range(144) if body[k * 26 + 8 + d // 8] & (0x80 >> (d % 8))]
            for k in range(len(body) // 26)]


def test_header_matches_app_capture():
    job = APP_JOB.read_bytes()
    env, page = px900.job_header(227)
    assert env == job[:39] and page == job[39:71]


def test_raster_layout_and_trailer():
    job = APP_JOB.read_bytes()
    assert job[-7:] == b"\x0c" + px900.frame("@")
    assert px900.raster(app_columns()) == job[71:-7]


def test_default_job_is_app_identical():
    assert b"".join(px900.build_job([app_columns()])) == APP_JOB.read_bytes()


@pytest.mark.parametrize("cut,half,expected", [
    ("each", True, "02020101"), ("each", False, "01010101"),
    ("job", True, "02000101"), ("job", False, "01000101"),
    ("none", True, "00000000"), ("none", False, "00000000"),
])
def test_cut_table(cut, half, expected):
    assert px900.JobOptions(cut=cut, half_cut=half).cut_bytes().hex() == expected


def test_density_and_speed_frames():
    env = px900.job_env(px900.JobOptions(density=-3))
    assert px900.frame("D", b"\x08") in env
    page = px900.page_env(10, px900.JobOptions(speed=2, margin=14))
    assert px900.frame("s", b"\x02") in page and px900.frame("T", b"\x0e\x00") in page
    with pytest.raises(ValueError):
        px900.job_env(px900.JobOptions(density=9))


def test_multi_page_structure():
    pages = [[[1]] * 5, [[2]] * 7]
    chunks = px900.build_job(pages)
    assert len(chunks) == 1 + 3 * 2 + 1
    assert chunks[1].startswith(px900.frame("L", (5).to_bytes(4, "little")))
    assert chunks[4].startswith(px900.frame("L", (7).to_bytes(4, "little")))
    assert chunks[3] == chunks[6] == b"\x0c" and chunks[-1] == px900.frame("@")


def test_render_text_stays_in_band():
    cols = px900.render_text("T13", 94, 130)
    dots = {d for c in cols for d in c}
    assert dots and min(dots) >= 94 and max(dots) <= 130


def test_multiline_and_mirror():
    g = px900.GEOMETRY[0x03]
    two = px900.render_text(["Line one", "two"], g.lo, g.hi)
    dots = {d for c in two for d in c}
    assert min(dots) >= g.lo and max(dots) <= g.hi
    one = px900.render_text("AB", g.lo, g.hi)
    assert px900.render_text("AB", g.lo, g.hi, mirror=True) == one[::-1]


def test_fixed_length():
    cols = px900.text_pages("x", px900.GEOMETRY[0x03], length_mm=50)[0]
    assert len(cols) == round((50 - px900.LENGTH_OVERHEAD_MM) * px900.DOTS_PER_MM)


def test_status_decode():
    raw = bytes.fromhex("14000003" + "00" * 74)
    st = px900.Status(raw)
    assert st.tape_width == "12 mm" and st.activity_name == "idle" and st.geometry.dots == 144


def test_tube_geometry_by_kind():
    tube = bytes.fromhex("1400000170") + bytes(73)
    plain6 = bytes.fromhex("1400000100") + bytes(73)
    assert px900.Status(tube).geometry == px900.Geometry(dots=144, lo=3, hi=66)
    assert px900.Status(plain6).geometry is None          # 6 mm tape not calibrated
    assert px900.Status(bytes.fromhex("1400000370") + bytes(73)).geometry is None


def test_no_cut_tail_is_feed_commands():
    pages = [[[1]] * 10]
    nocut = px900.build_job(pages, px900.JobOptions(cut="none"))
    assert nocut[1].startswith(px900.frame("L", (10).to_bytes(4, "little")))   # no blank rows
    assert px900.tail_feeds(px900.JobOptions(cut="none")) == 2
    assert px900.tail_feeds(px900.JobOptions()) == 0
    assert px900.tail_feeds(px900.JobOptions(cut="none", tail_mm=0)) == 0


def test_21mm_tube_geometry():
    st = px900.Status(bytes.fromhex("1400000570") + bytes(73))
    assert st.geometry == px900.Geometry(dots=288, lo=3, hi=278)


def test_text_height_band():
    g = px900.GEOMETRY_KIND[(0x05, 0x70)]
    lo, hi = px900.text_band(g, 6)
    assert hi - lo + 1 == round(6 * px900.DOTS_PER_MM / px900.cap_ratio())
    assert abs((lo + hi) - (g.lo + g.hi)) <= 1
    assert px900.text_band(g, None) == (g.lo, g.hi)
    with pytest.raises(px900.PX900Error):
        px900.text_band(px900.GEOMETRY[0x03], 9)


def test_cap_height_renders_to_size():
    g = px900.GEOMETRY_KIND[(0x05, 0x70)]
    lo, hi = px900.text_band(g, 6)
    cols = px900.render_text("H", lo, hi)
    dots = [d for c in cols for d in c]
    assert abs((max(dots) - min(dots) + 1) - 6 * px900.DOTS_PER_MM) <= 2


def test_status_problems():
    ok = bytes.fromhex("1400000300") + bytes(73)
    cover = bytearray(ok); cover[2] = 0x21; cover[5] = 0x80
    notape = bytearray(ok); notape[3] = 0x00
    assert px900.Status(ok).problem is None
    assert "cover" in px900.Status(bytes(cover)).problem
    assert "no tape" in px900.Status(bytes(notape)).problem


def test_problem_during_job_fails_result():
    r = px900.PrintResult(transitions=[0, 2, 5, 0], disengage=b"\x03\x00\x00")
    assert r.ok
    r.problems.append("top cover is open")
    assert not r.ok
