"""Employee master lookup: finds code/name/DOJ columns automatically, then checks and corrects extracted rows."""
import re
import warnings
from difflib import SequenceMatcher

import pandas as pd

warnings.filterwarnings("ignore", message=".*dayfirst.*|.*Could not infer format.*")

ROLE_KEYS = {
    "ec": ["emp code", "empcode", "employee code", "ec no", "ec code", "code", "emp no", "empno", "emp id", "employee id", "ecno", "ec"],
    "name": ["employee name", "emp name", "name"],
    "doj": ["date of joining", "joining", "doj", "d.o.j", "join date"],
    "dept": ["department", "dept"],
}
detected = {}


def _clean(s):
    return re.sub(r"[^a-z0-9 ]", "", str(s).lower().replace(".", " ").replace("_", " ")).strip()


def _fmt_date(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
        return None
    iso = isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}", v.strip())
    d = pd.to_datetime(v, dayfirst=not iso, errors="coerce")
    return None if pd.isna(d) else d.strftime("%d/%m/%Y")


def _code(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = re.sub(r"\.0$", "", str(v).strip())
    s = re.sub(r"\D", "", s)
    return s or None


def _roles_by_header(row):
    found = {}
    for j, cell in enumerate(row):
        c = _clean(cell)
        if not c:
            continue
        for role in ("doj", "dept", "name", "ec"):
            if role in found:
                continue
            for k in ROLE_KEYS[role]:
                kk = _clean(k)
                if c == kk or (len(kk) > 3 and kk in c):
                    found[role] = j
                    break
            if found.get(role) == j:
                break
    return found


def _roles_by_content(df):
    found, best = {}, {}
    for j in df.columns:
        col = df[j].dropna()
        if len(col) < 3:
            continue
        s = col.astype(str).str.strip()
        codes = s.map(_code)
        ec_share = (codes.str.len() == 8).mean() if codes.notna().any() else 0
        d_share = col.map(_fmt_date).notna().mean() if s.str.contains(r"[/\-.]").mean() > 0.5 else 0
        name_share = s.str.contains(r"^[A-Za-z .]+$").mean() * (s.str.contains(" ").mean())
        for role, sc in (("ec", ec_share), ("doj", d_share), ("name", name_share)):
            if sc > best.get(role, 0.6):
                best[role], found[role] = sc, j
    return found


def load_master(paths):
    """paths: one Excel/CSV path or a list. Returns DataFrame [ec, name, doj, dept]."""
    paths = [paths] if isinstance(paths, str) else list(paths)
    frames = []
    detected.clear()
    for path in paths:
        sheets = ({"csv": pd.read_csv(path, header=None, dtype=object)} if path.lower().endswith(".csv")
                  else pd.read_excel(path, sheet_name=None, header=None, dtype=object))
        for sname, raw in sheets.items():
            raw = raw.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
            if raw.empty:
                continue
            roles, start = {}, 0
            for i in range(min(15, len(raw))):
                r = _roles_by_header(raw.iloc[i].tolist())
                if len(r) >= 2 and "ec" in r:
                    roles, start = r, i + 1
                    break
            how = "header"
            if not roles:
                roles, how = _roles_by_content(raw), "content"
            if "ec" not in roles or "name" not in roles:
                detected[f"{path}:{sname}"] = f"skipped (found {roles})"
                continue
            body = raw.iloc[start:]
            out = pd.DataFrame({
                "ec": body.iloc[:, roles["ec"]].map(_code),
                "name": body.iloc[:, roles["name"]].astype(str).str.strip(),
                "doj": body.iloc[:, roles["doj"]].map(_fmt_date) if "doj" in roles else None,
                "dept": body.iloc[:, roles["dept"]].astype(str).str.strip() if "dept" in roles else None,
            })
            out = out[out["ec"].notna() & out["name"].ne("") & out["name"].ne("nan")]
            detected[f"{path}:{sname}"] = f"{how}: " + ", ".join(f"{k}=col {v}" for k, v in roles.items()) + f" ({len(out)} rows)"
            frames.append(out)
    if not frames:
        raise ValueError("No employee table found; see master.detected")
    m = pd.concat(frames, ignore_index=True).drop_duplicates("ec", keep="first").reset_index(drop=True)
    return m


def _toks(s):
    s = re.sub(r"\b(dr|mr|mrs|ms|shri|smt)\b\.?", " ", str(s).lower())
    return sorted(t for t in re.sub(r"[^a-z ]", " ", s).split() if t)


def name_sim(a, b):
    ta, tb = _toks(a), _toks(b)
    if not ta or not tb:
        return 0.0
    return max(SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio(),
               SequenceMatcher(None, " ".join(_toks(a)), " ".join(_toks(b))).ratio())


def _near_codes(code, codes):
    out = []
    for c in codes:
        if abs(len(c) - len(code)) > 1:
            continue
        if SequenceMatcher(None, code, c).ratio() >= 0.85:
            out.append(c)
    return out


def _flag(df, i, msg, field):
    df.at[i, "needs_verification"] = True
    cur = df.at[i, "flag_reason"] if "flag_reason" in df.columns else ""
    df.at[i, "flag_reason"] = (str(cur) + "; " if isinstance(cur, str) and cur else "") + msg
    ff = df.at[i, "flag_fields"] if "flag_fields" in df.columns else ""
    parts = [p for p in str(ff).split(",") if p and p != "nan"]
    if field not in parts:
        parts.append(field)
    if "flag_fields" in df.columns:
        df.at[i, "flag_fields"] = ",".join(sorted(parts))


def _unflag(df, i, field):
    """Drop flag reasons for a field that the master has just corrected."""
    reasons = [p for p in str(df.at[i, "flag_reason"] or "").split("; ") if p and not p.startswith(f"{field}:")]
    df.at[i, "flag_reason"] = "; ".join(reasons)
    parts = [p for p in str(df.at[i, "flag_fields"] or "").split(",") if p and p != field]
    df.at[i, "flag_fields"] = ",".join(sorted(parts))
    df.at[i, "needs_verification"] = bool(reasons)


def apply_master(df, master, ec_col="ec_no", name_col="name", doj_col="date_of_joining", accept=0.6):
    """Corrects name / DOJ from the master when the EC number and name agree; flags everything else.
    Adds a 'master_note' column describing each change."""
    df = df.copy()
    by_ec = master.set_index("ec")
    codes = list(by_ec.index)
    notes = []
    for i, r in df.iterrows():
        note = ""
        if str(r.get("flag_reason", "")).startswith("ERROR"):
            notes.append(note)
            continue
        ec = _code(r.get(ec_col))
        nm = r.get(name_col) if isinstance(r.get(name_col), str) else ""
        rec = None
        if ec and ec in by_ec.index:
            rec = by_ec.loc[ec]
            if name_sim(nm, rec["name"]) < accept:
                rec = None
                alt = [(name_sim(nm, n), c) for c, n in by_ec["name"].items()]
                best = max(alt) if alt else (0, None)
                hint = f" (name looks like {by_ec.loc[best[1], 'name']}, code {best[1]})" if best[0] >= 0.8 else ""
                _flag(df, i, f"EC {ec} belongs to {by_ec.loc[ec, 'name']}, form name differs{hint}", ec_col)
                note = "EC found but name differs"
        elif ec:
            near = _near_codes(ec, codes)
            near = [c for c in near if name_sim(nm, by_ec.loc[c, "name"]) >= accept]
            if len(near) == 1:
                df.at[i, ec_col] = near[0]
                _unflag(df, i, ec_col)
                rec, note = by_ec.loc[near[0]], f"EC {ec} corrected to {near[0]}. "
                ec = near[0]
            else:
                _flag(df, i, f"EC {ec} not in master", ec_col)
                note = "EC not in master"
        if rec is not None:
            if name_sim(nm, rec["name"]) < 0.999 and nm != rec["name"]:
                note += f"name '{nm}' -> '{rec['name']}'. "
                df.at[i, name_col] = rec["name"]
            if nm:
                _unflag(df, i, name_col)
            if rec["doj"] and doj_col in df.columns and r.get(doj_col) != rec["doj"]:
                note += f"DOJ '{r.get(doj_col)}' -> '{rec['doj']}'. "
                df.at[i, doj_col] = rec["doj"]
                _unflag(df, i, doj_col)
            if note:
                note = "Master: " + note.strip()
        notes.append(note)
    df["master_note"] = notes
    return df
