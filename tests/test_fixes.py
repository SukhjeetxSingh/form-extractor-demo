from formx.fixes import post_fix, fix_far, fix_near, NAD

def test_far():
    assert fix_far("5/12")[0] == "6/12"
    assert fix_far("6/6") == ("6/6", None)
    assert fix_far("5/14")[1] and fix_far("T.C.B")[1]

def test_near():
    assert fix_near("N/6") == ("N6", None)
    assert fix_near("N1G")[0] == "N6"
    assert fix_near("ME")[0] == "N8"
    assert fix_near("N18") == ("N18", None)

def test_sr_vs_ec():
    v, n = post_fix({"sr_no": "20000051", "ec_no": "20000051"})
    assert v["sr_no"] is None and n

def test_area_age_sex():
    v, _ = post_fix({"area_of_work": "49/M", "age": "49", "sex": None})
    assert v["area_of_work"] is None and v["sex"] == "M"

def test_bracket():
    v, _ = post_fix({"cns": NAD})
    assert all(v[k] == NAD for k in ("cvs", "respiratory", "gi", "skeletal", "skin_genitals"))

def test_bmi_unit_note():
    v, _ = post_fix({"measurement_notes": "17kg/m2"})
    assert v["measurement_notes"] is None

def test_glass_copy_flag():
    _, n = post_fix({"far_R_noglass": "6/6", "far_R_glass": "6/6"})
    assert any(f == "far_R_glass" for f, _ in n)

def test_diet():
    assert post_fix({"diet": "Wg"})[0]["diet"] == "Veg"
    assert post_fix({"diet": "veg"})[0]["diet"] == "Veg"
