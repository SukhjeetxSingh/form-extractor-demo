
"""Deterministic stand-in used by the test-suite (FORMX_FAKE=1). Never used in production."""
import json
import itertools

_counter = itertools.count(1)


class FakeEngine:
    def read(self, pages, max_new_tokens=1100, prompt=None):
        out = []
        for _ in pages:
            if prompt:
                out.append({"text": "42", "token_ends": [1, 2], "probs": [0.99, 0.98]})
                continue
            n = next(_counter)
            d = {"sr_no": str(n), "name": "TEST", "ec_no": f"2000{n:04d}", "exam_date": "15/12/2026", "dob": "20.08.1988",
                 "age": "38", "sex": "M", "height_cm": "173", "weight_kg": "105", "bp": "160/100", "pulse": "84", "spo2": "98",
                 "bmi": "35", "cvs": "NAD", "remarks": None, "page_ok": True, "signature_present": True}
            if n % 7 == 0:
                d["weight_kg"] = "150"
            text = json.dumps(d)
            out.append({"text": text, "token_ends": list(range(1, len(text) + 1)), "probs": [0.99] * len(text)})
        return out
