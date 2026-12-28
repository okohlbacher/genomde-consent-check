"""May data collected on one date be used for research on another? (experimental)

Follows the rules discussed for GRZ/KDK (grz-tools PR 781). Whenever a consent leaves room for
interpretation, the answer is no:

  prospective    the last consent signed on or before the data date permits MDAT erheben (.6) on that date, and
                 it and every later consent permit scientific use (.8) on the usage date. A later 1.7.2 consent
                 must also permit retrospective use (.45): a missing answer is read as deny.
  retrospective  the last consent signed on or before the usage date, if later than the data, is a 1.7.2 consent
                 that permits .45 and .8.

Within one signing date all resources are merged and deny wins. A policy that is not stated falls back to its
module (.1, .44); a module permit covers MDAT erheben for 5 years only. Consents signed after the usage date are
ignored. dataPeriod is not evaluated.
"""
from datetime import date

from .checker import DOC_OIDS, NOT_CONSENT, P, ymd

COLLECT, USE, RETRO, PATDAT, PATDAT_RETRO = 6, 8, 45, 1, 44
NOT_BINDING = {"3543", "3544"}  # filled in by the minors themselves; the guardians' form (3542) decides


def _anniversary(d, years):
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return d.replace(year=d.year + years, day=28)


def _forms(r):
    oids = {(p.get("uri") or "").rsplit(".", 1)[-1] for p in r.get("policy") or []
            if ".777.24.2." in (p.get("uri") or "")}
    return {o for o in oids if o in DOC_OIDS and DOC_OIDS[o][0].isdigit()}


def _within(period, day):
    start, end = ymd(period.get("start") or ""), ymd(period.get("end") or "")
    return bool(start) and start <= day and (not period.get("end") or bool(end) and day <= end)


def _state(resources, n, day):
    """True = permitted on day, False = denied, None = not stated. A deny does not expire."""
    state = None
    for r in resources:
        root = r["provision"]
        for s in root.get("provision") or []:
            codes = {x.get("code") for c in s.get("code") or [] for x in c.get("coding") or []}
            if P + str(n) not in codes:
                continue
            if s.get("type") != "permit":
                return False
            state = bool(state) or (_within(s.get("period") or {}, day) and _within(root.get("period") or {}, day))
    return state


def _permits(resources, n, module, day):
    state = _state(resources, n, day)
    return bool(_state(resources, module, day)) if state is None else state


def evaluate(consents, data_date, usage_date):
    """-> (granted, reason, notes) for all consents of ONE person."""
    by_day, notes = {}, []
    for i, r in enumerate(consents):
        signed, forms = ymd(r.get("dateTime") or ""), _forms(r)
        if r.get("status") != "active":
            notes.append(f"consent #{i} ignored: status {r.get('status')!r}")
        elif not isinstance(r.get("provision"), dict) or not signed:
            notes.append(f"consent #{i} ignored: no provision or no valid dateTime")
        elif not forms - NOT_BINDING:
            notes.append(f"consent #{i} ignored: policy.uri names no binding MII Broad Consent form")
        elif signed > usage_date:
            notes.append(f"consent #{i} ignored: signed {signed}, after the usage date")
        else:
            by_day.setdefault(signed, []).append((r, forms))
            start = ymd((r["provision"].get("period") or {}).get("start") or "")
            if start and start != signed:
                notes.append(f"consent #{i}: period starts {start}, dateTime is {signed}; dateTime is taken as the signature date")
    timeline = [(d, [r for r, _ in rs], any(DOC_OIDS[f].startswith("1.7") and f not in NOT_CONSENT for _, fs in rs for f in fs))
                for d, rs in sorted(by_day.items())]
    if not timeline:
        return False, "no usable consent", notes

    before = [i for i, (d, _, _) in enumerate(timeline) if d <= data_date]
    why = "no consent signed on or before the data date"
    if before:
        signed, res, _ = timeline[before[-1]]
        collect = _state(res, COLLECT, data_date)
        if collect is None:
            collect = bool(_state(res, PATDAT, data_date)) and data_date <= _anniversary(signed, 5)
        if not collect:
            why = f"consent of {signed} does not permit collecting data (.6) on the data date"
        else:
            why = None
            for i, (d, later, v172) in enumerate(timeline[before[-1]:]):
                if not _permits(later, USE, PATDAT, usage_date):
                    why = f"consent of {d} does not permit scientific use (.8) on the usage date"
                elif i and v172 and not _permits(later, RETRO, PATDAT_RETRO, usage_date):
                    why = f"later 1.7.2 consent of {d} does not permit retrospective use (.45)"
                if why:
                    break
            if why is None:
                return True, f"prospective: consent of {signed} covers the data date", notes

    d, last, v172 = timeline[-1]
    if d <= data_date:
        return False, why, notes
    if not v172:
        return False, f"{why}; last consent ({d}) has no retrospective module", notes
    if not _permits(last, USE, PATDAT, usage_date) or not _permits(last, RETRO, PATDAT_RETRO, usage_date):
        return False, f"{why}; last consent ({d}) does not permit retrospective use", notes
    return True, f"retrospective: 1.7.2 consent of {d} permits use of earlier data (.45)", notes
