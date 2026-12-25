"""Scrape the Bellhaven site, match it to the CRM, write proposals.json. Never writes to the CRM."""
import hashlib, html, json, os, re, urllib.request
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

ROOT = Path(__file__).parent
BASE = os.environ.get("BELLHAVEN_BASE", "https://analyst-assessment-production.up.railway.app")
PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
CARE = {"Assisted Living": "Assisted Living", "Memory Support": "Memory Care",
        "Short-Term Rehabilitation & Nursing": "Skilled Nursing"}


def token():
    t = os.environ.get("BELLHAVEN_TOKEN")
    if not t and (ROOT / ".env").exists():
        t = (ROOT / ".env").read_text(encoding="utf-8-sig").strip().split("=", 1)[-1]
    if not t:
        raise SystemExit("Put BELLHAVEN_TOKEN=your_token in a file named .env")
    return t.strip()


def request(path, method="GET", body=None):
    headers = {"Content-Type": "application/json"}
    if path.startswith("/api/"):
        headers["Authorization"] = f"Bearer {token()}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("utf-8")
    return json.loads(text) if path.startswith("/api/") else text


def all_accounts():
    found, page = {}, 1
    while True:
        rows = request("/api/v1/accounts?" + urlencode({"page": page, "page_size": 50}))["data"]
        new = [r for r in rows if r["account_id"] not in found]
        if not new:
            return list(found.values())
        found.update((r["account_id"], r) for r in new)
        page += 1


# ---------- scraper ----------
def text(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).strip()


def scrape():
    """Crawl every page reachable from the home page; some communities are not in the directory."""
    queue, seen, locations = ["/"], set(), []
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        page = request(path)
        for href in re.findall(r'href="([^"#]+)"', page):
            u = urlsplit(urljoin(BASE + path, href))
            if u.netloc == urlsplit(BASE).netloc and (u.path == "/about" or u.path.startswith("/communities")):
                queue.append(u.path + ("?" + u.query if u.query else ""))
        if re.match(r"/communities/[\w-]+$", path):
            fields = {text(k): v for k, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S)}
            address = [text(x) for x in re.split(r"<br\s*/?>", fields["Address"])]
            if len(address) < 2:
                address = text(fields["Address"]).split("\n")
            city, state, zip_ = re.match(r"(.+),\s*([A-Z]{2})\s+(\d{5})", address[-1].strip()).groups()
            offers = fields["Care Offerings"]
            locations.append({
                "slug": path.rsplit("/", 1)[1], "url": BASE + path,
                "name": text(re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S).group(1)),
                "street": address[0].strip(), "city": city, "state": state, "zip": zip_,
                "care": [c for c in CARE if c in html.unescape(offers)],
                "phone": text(fields.get("Phone", "")),
            })
    if len(locations) < 30:
        raise SystemExit(f"Only {len(locations)} locations scraped; site layout may have changed.")
    return sorted(locations, key=lambda x: x["slug"])


# ---------- matching ----------
WORDS = {"street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "boulevard": "blvd", "lane": "ln",
         "pike": "pk", "west": "w", "north": "n", "northwest": "nw", "rehabilitation": "rehab"}


def norm(s):
    words = re.sub(r"[^a-z0-9 ]", " ", s.lower().replace("&", " and ")).split()
    return " ".join(WORDS.get(w, w) for w in words if w != "the")


def same_street(loc, a):
    return norm(loc["street"]) == norm(a["billing_street"]) and loc["state"] == a["billing_state"] \
        and norm(loc["city"]) == norm(a["billing_city"])


def is_match(loc, a):
    if same_street(loc, a):
        return True
    # PO Box billing addresses: fall back to exact name + city + state
    return a["billing_street"].lower().startswith("po box") and norm(loc["name"]) == norm(a["name"]) \
        and norm(loc["city"]) == norm(a["billing_city"]) and loc["state"] == a["billing_state"]


def has_billing(a):
    return float(a["lifetime_revenue"] or 0) > 0 and float(a["outstanding_ar"] or 0) > 0


def proposal(kind, title, evidence, actions, confidence="high"):
    key = json.dumps([kind, actions], sort_keys=True)
    return {"id": hashlib.sha1(key.encode()).hexdigest()[:12], "kind": kind, "title": title,
            "evidence": evidence, "actions": actions, "confidence": confidence}


def update(a, **fields):
    return {"op": "update", "account_id": a["account_id"], "name": a["name"], "fields": fields}


def new_account(loc, parent_id):
    return {"name": loc["name"], "parent_id": parent_id, "billing_street": loc["street"],
            "billing_city": loc["city"], "billing_state": loc["state"], "billing_zip": loc["zip"],
            "care_type": CARE[loc["care"][0]], "status": "Active", "phone": loc["phone"]}


def describe(a):
    return (f"CRM {a['account_id']}: '{a['name']}', parent '{a['parent_name'] or 'none'}', "
            f"{a['billing_street']}, {a['billing_city']} {a['billing_state']} {a['billing_zip']}, "
            f"phone {a['phone']}, revenue {a['lifetime_revenue']}, AR {a['outstanding_ar']}")


def match(locations, accounts):
    bh = next(a["account_id"] for a in accounts if a["name"] == PARENT_NAME)
    # Accounts already retired by an earlier approval are ignored.
    live = [a for a in accounts if not a["duplicate_of_account"] and not a["chow_current_account"]
            and "(Parent Account)" not in a["name"]]
    out, used, summary = [], set(), []

    for loc in locations:
        site = (f"Website: '{loc['name']}', {loc['street']}, {loc['city']} {loc['state']} {loc['zip']}, "
                f"{' + '.join(loc['care'])}, phone {loc['phone']} ({loc['url']})")
        hits = [a for a in live if is_match(loc, a)]
        used.update(a["account_id"] for a in hits)

        if not hits:
            near = [a for a in live if norm(a["billing_city"]) == norm(loc["city"]) and a["billing_state"] == loc["state"]]
            out.append(proposal("new", f"Create account: {loc['name']}",
                                [site, "No CRM account at this address."] +
                                [f"Same city, different address (not matched): {describe(a)}" for a in near],
                                [{"op": "create", "fields": new_account(loc, bh)}],
                                "medium" if near else "high"))
            summary.append((loc["name"], "new", ""))
            continue

        # Survivor: already Bellhaven, then billing history, phone, name, lowest id.
        hits.sort(key=lambda a: (a["parent_id"] != bh, not has_billing(a), a["phone"] != loc["phone"],
                                 norm(a["name"]) != norm(loc["name"]), a["account_id"]))
        keep, extras = hits[0], hits[1:]
        sure = "high" if len(hits) == 1 or keep["parent_id"] == bh else "medium"

        for dup in extras:
            if has_billing(dup):
                out.append(proposal("billing-duplicate", f"Flag duplicate with open AR: {dup['name']}",
                                    [site, describe(dup), "Same address as " + describe(keep)],
                                    [update(dup, status="Needs Review",
                                            note=f"Possible duplicate of {keep['account_id']}; has open AR.")], "medium"))
            else:
                out.append(proposal("duplicate", f"Mark duplicate: {dup['name']} -> {keep['name']}",
                                    [site, "Loser: " + describe(dup), "Survivor: " + describe(keep)],
                                    [update(dup, duplicate_of_account=keep["account_id"], status="Inactive",
                                            note=f"Duplicate of {keep['account_id']} (same address).")], sure))

        fix = {}
        if norm(keep["name"]) != norm(loc["name"]):
            fix["name"] = loc["name"]
        if keep["billing_zip"] != loc["zip"]:
            fix["billing_zip"] = loc["zip"]
        if keep["care_type"] not in [CARE[c] for c in loc["care"]]:
            fix["care_type"] = CARE[loc["care"][0]]
        if keep["status"] != "Active":
            fix["status"] = "Active"

        if keep["parent_id"] != bh and has_billing(keep):
            out.append(proposal("chow", f"Change of ownership: {loc['name']}",
                                [site, describe(keep), "Revenue AND open AR: SOP says keep the old account "
                                 "unchanged, create a new one and link it with chow_current_account."],
                                [{"op": "chow", "account_id": keep["account_id"], "name": keep["name"],
                                  "fields": new_account(loc, bh)}], sure))
            summary.append((loc["name"], "change of ownership", keep["account_id"]))
            continue
        reasons = [site, describe(keep)]
        if keep["parent_id"] != bh:
            fix["parent_id"] = bh
            reasons.append("No revenue + open AR combination, so SOP allows re-parenting directly.")
        if fix:
            out.append(proposal("fix", f"Fix {', '.join(fix)}: {keep['name']}", reasons, [update(keep, **fix)], sure))
        summary.append((loc["name"], "needs fix" if fix else "confident match", keep["account_id"]))

    for a in live:
        if a["parent_id"] != bh or a["account_id"] in used or a["status"] == "Needs Review":
            continue
        moved = [b for b in live if b["account_id"] != a["account_id"] and b["parent_id"] != bh
                 and norm(b["billing_street"]) == norm(a["billing_street"]) and b["billing_city"] == a["billing_city"]]
        why = [describe(a), "Under Bellhaven but not on the website."]
        if len(moved) == 1 and has_billing(a):
            out.append(proposal("chow", f"Sold: link {a['name']} -> {moved[0]['name']}",
                                why + ["New owner's account already exists: " + describe(moved[0]),
                                       "Revenue AND open AR: old account keeps its parent; only chow_current_account is set."],
                                [update(a, chow_current_account=moved[0]["account_id"])]))
        else:
            out.append(proposal("departed", f"Flag for review: {a['name']}",
                                why + [describe(b) for b in moved] +
                                ["No proof of the new owner, so flag it and leave the parent alone."],
                                [update(a, status="Needs Review",
                                        note="Not listed on Bellhaven website; confirm ownership.")], "medium"))
        summary.append((a["name"], "not on website", a["account_id"]))
    return out, summary


def load(name, default):
    p = ROOT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save(name, data):
    tmp = ROOT / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(ROOT / name)


def run():
    locations, accounts = scrape(), all_accounts()
    proposals, summary = match(locations, accounts)
    decided = load("decisions.json", {})
    pending = [p for p in proposals if p["id"] not in decided]
    save("proposals.json", pending)
    save("locations.json", locations)
    save("matches.json", summary)
    print(f"{len(locations)} locations, {len(accounts)} accounts, {len(pending)} proposals to review "
          f"({len(proposals) - len(pending)} already decided)")
    return pending


if __name__ == "__main__":
    run()
