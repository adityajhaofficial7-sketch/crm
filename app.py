"""Local review app: python app.py, then open http://127.0.0.1:8000. Writes only on Approve."""
import html, secrets, urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import pipeline as pl

SECRET = secrets.token_hex(16)  # stops other web pages from submitting approvals
message = ""


def apply(action):
    if action["op"] == "update":
        pl.request(f"/api/v1/accounts/{action['account_id']}", "PATCH", action["fields"])
        return
    f = action["fields"]
    # Re-use an account created by an earlier, half-finished attempt.
    existing = [a for a in pl.all_accounts() if a["parent_id"] == f["parent_id"] and a["status"] == "Active"
                and pl.norm(a["billing_street"]) == pl.norm(f["billing_street"])
                and a["billing_zip"] == f["billing_zip"] and a["account_id"] != action.get("account_id")]
    if existing:
        new_id = existing[0]["account_id"]
    else:
        res = pl.request("/api/v1/accounts", "POST", f)
        new_id = (res.get("data") or res)["account_id"]
    if action["op"] == "chow":
        pl.request(f"/api/v1/accounts/{action['account_id']}", "PATCH", {"chow_current_account": new_id})


def page():
    e = lambda x: html.escape(str(x))
    items = pl.load("proposals.json", [])
    cards = []
    for p in items:
        changes = []
        for a in p["actions"]:
            head = {"update": f"Update {a.get('name')} ({a.get('account_id')})", "create": "Create new account",
                    "chow": f"Create new account and link old one {a.get('account_id')}"}[a["op"]]
            rows = "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in a["fields"].items())
            changes.append(f"<b>{e(head)}</b><table border=1 cellpadding=4>{rows}</table>")
        cards.append(
            f"<section><h3>{e(p['title'])} <small>[{e(p['kind'])}, {e(p['confidence'])} confidence]</small></h3>"
            f"<ul>{''.join(f'<li>{e(x)}</li>' for x in p['evidence'])}</ul>{''.join(changes)}"
            f"<form method=post><input type=hidden name=id value={p['id']}>"
            f"<input type=hidden name=s value={SECRET}>"
            "<button name=d value=approved>Approve</button> <button name=d value=rejected>Reject</button></form></section>")
    return ("<!doctype html><meta charset=utf-8><title>Bellhaven review</title>"
            "<style>body{font:14px sans-serif;max-width:900px;margin:auto;padding:16px}"
            "section{border:1px solid #ccc;border-radius:6px;padding:0 16px 16px;margin:16px 0}"
            "button{padding:8px 20px;margin-top:8px}</style>"
            f"<h1>{len(items)} proposals to review</h1><p><b>{e(message)}</b></p>{''.join(cards)}")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = page().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        global message
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        items = pl.load("proposals.json", [])
        p = next((x for x in items if x["id"] == form.get("id")), None)
        if p and form.get("s") == SECRET and form.get("d") in ("approved", "rejected"):
            try:
                if form["d"] == "approved":
                    for action in p["actions"]:
                        apply(action)
                decided = pl.load("decisions.json", {})
                decided[p["id"]] = {"decision": form["d"], "title": p["title"],
                                    "at": datetime.now(timezone.utc).isoformat()}
                pl.save("decisions.json", decided)
                pl.save("proposals.json", [x for x in items if x["id"] != p["id"]])
                message = f"{form['d'].title()}: {p['title']}"
            except urllib.error.HTTPError as err:
                message = f"FAILED ({err.code}): {err.read().decode()[:500]}"
            except Exception as err:
                message = f"FAILED: {err}"
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()


if __name__ == "__main__":
    pl.run()
    print("Open http://127.0.0.1:8000  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
