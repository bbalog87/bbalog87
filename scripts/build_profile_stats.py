#!/usr/bin/env python3
"""Build the profile statistics cards and the "recently active" list.

Runs daily in GitHub Actions (.github/workflows/profile-stats.yml) with the
workflow's own GITHUB_TOKEN; no third-party service and no extra packages.

Reads public data for one GitHub user through the GraphQL API and writes:
  assets/stats-{light,dark}.svg       repositories, stars, contributions
  assets/languages-{light,dark}.svg   languages across own (non-fork) repositories
  assets/activity-{light,dark}.svg    contribution calendar, last 12 months
  README.md                           block between RECENT:START and RECENT:END

Offline test: python scripts/build_profile_stats.py --data sample.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

# Languages that describe reports or documents rather than code written by the user.
IGNORED_LANGUAGES = {"HTML", "CSS", "TeX", "Roff", "Rich Text Format", "PostScript", "SCSS"}

QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    followers { totalCount }
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      nodes {
        name description url stargazerCount forkCount pushedAt
        primaryLanguage { name color }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

THEMES = {
    "light": {
        "bg": "#FFFFFF", "border": "#D5DEDC", "title": "#0B4F4B", "text": "#1C2B30",
        "muted": "#5B6B70", "empty": "#EBF0EF",
        "scale": ["#CBE7E3", "#86C9C0", "#3E9C92", "#0B6E69"],
    },
    "dark": {
        "bg": "#0D1117", "border": "#30363D", "title": "#7FD6CB", "text": "#E6EDF3",
        "muted": "#8B949E", "empty": "#161B22",
        "scale": ["#0E3B38", "#13625C", "#1F9488", "#4FD1C1"],
    },
}
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def fetch(login: str, token: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql", data=body,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": f"{login}-profile-stats"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    if out.get("errors"):
        sys.exit(f"GraphQL error: {out['errors']}")
    return out["data"]["user"]


def esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def svg_open(w: int, h: int, t: dict, title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{esc(title)}"><title>{esc(title)}</title>'
            f'<rect x="0.5" y="0.5" width="{w-1}" height="{h-1}" rx="6" fill="{t["bg"]}" stroke="{t["border"]}"/>'
            f'<g font-family="{FONT}">')


def card_stats(user: dict, t: dict) -> str:
    repos = user["repositories"]["nodes"]
    cc = user["contributionsCollection"]
    items = [
        ("Public repositories", user["repositories"]["totalCount"]),
        ("Stars received", sum(r["stargazerCount"] for r in repos)),
        ("Contributions, last 12 months", cc["contributionCalendar"]["totalContributions"]),
        ("Commits, last 12 months", cc["totalCommitContributions"] + cc["restrictedContributionsCount"]),
        ("Pull requests and issues", cc["totalPullRequestContributions"] + cc["totalIssueContributions"]),
        ("Followers", user["followers"]["totalCount"]),
    ]
    w, h = 420, 205
    s = [svg_open(w, h, t, "GitHub statistics")]
    s.append(f'<text x="24" y="38" font-size="17" font-weight="600" fill="{t["title"]}">GitHub activity</text>')
    for i, (label, val) in enumerate(items):
        y = 72 + i * 22
        s.append(f'<text x="24" y="{y}" font-size="13.5" fill="{t["muted"]}">{esc(label)}</text>')
        s.append(f'<text x="{w-24}" y="{y}" font-size="14" font-weight="600" fill="{t["text"]}" '
                 f'text-anchor="end">{val:,}</text>')
    s.append("</g></svg>")
    return "".join(s)


def language_totals(user: dict, top: int = 7) -> list[tuple[str, str, float]]:
    tot: dict[str, list] = {}
    for r in user["repositories"]["nodes"]:
        for e in r["languages"]["edges"]:
            name = e["node"]["name"]
            if name in IGNORED_LANGUAGES:
                continue
            tot.setdefault(name, [e["node"]["color"] or "#888888", 0])[1] += e["size"]
    total = sum(v[1] for v in tot.values()) or 1
    ranked = sorted(tot.items(), key=lambda kv: -kv[1][1])
    out = [(k, v[0], v[1] / total) for k, v in ranked[:top]]
    rest = 1 - sum(p for _, _, p in out)
    if rest > 0.005:
        out.append(("Other", "#9AA5A8", rest))
    return out


def card_languages(user: dict, t: dict) -> str:
    langs = language_totals(user)
    w = 420
    rows = (len(langs) + 1) // 2
    h = max(205, 96 + rows * 24)
    s = [svg_open(w, h, t, "Languages in public repositories")]
    s.append(f'<text x="24" y="38" font-size="17" font-weight="600" fill="{t["title"]}">Languages</text>')
    x, bar_w = 24.0, w - 48
    s.append(f'<clipPath id="bar"><rect x="24" y="54" width="{bar_w}" height="10" rx="5"/></clipPath><g clip-path="url(#bar)">')
    for name, color, p in langs:
        s.append(f'<rect x="{x:.2f}" y="54" width="{p*bar_w:.2f}" height="10" fill="{color}"/>')
        x += p * bar_w
    s.append("</g>")
    for i, (name, color, p) in enumerate(langs):
        col, row = i % 2, i // 2
        cx, cy = 24 + col * 190, 92 + row * 24
        s.append(f'<circle cx="{cx+5}" cy="{cy-4}" r="5" fill="{color}"/>')
        s.append(f'<text x="{cx+16}" y="{cy}" font-size="13" fill="{t["text"]}">{esc(name)} '
                 f'<tspan fill="{t["muted"]}">{p*100:.1f}%</tspan></text>')
    s.append("</g></svg>")
    return "".join(s)


def card_activity(user: dict, t: dict) -> str:
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    total = user["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    counts = sorted(d["contributionCount"] for w in weeks for d in w["contributionDays"] if d["contributionCount"])
    # Colour steps at quartiles of the non-zero days, so a few busy days do not wash out the rest.
    q = [counts[int(len(counts) * f)] for f in (0.25, 0.5, 0.75)] if counts else [1, 2, 3]
    cell, gap, left, top = 11, 3, 24, 58
    w = left * 2 + len(weeks) * (cell + gap) - gap
    h = top + 7 * (cell + gap) + 34
    s = [svg_open(w, h, t, "Contributions in the last 12 months")]
    s.append(f'<text x="{left}" y="38" font-size="17" font-weight="600" fill="{t["title"]}">'
             f'{total:,} contributions in the last 12 months</text>')
    last_month = None
    for wi, wk in enumerate(weeks):
        for d in wk["contributionDays"]:
            day = dt.date.fromisoformat(d["date"])
            c = d["contributionCount"]
            level = 0 if c == 0 else 1 + sum(c > v for v in q)
            fill = t["empty"] if level == 0 else t["scale"][min(level, 4) - 1]
            x = left + wi * (cell + gap)
            y = top + ((day.weekday() + 1) % 7) * (cell + gap)
            s.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{fill}">'
                     f'<title>{d["date"]}: {c}</title></rect>')
        first = dt.date.fromisoformat(wk["contributionDays"][0]["date"])
        if first.month != last_month and first.day <= 7 and wi < len(weeks) - 2:
            s.append(f'<text x="{left + wi*(cell+gap)}" y="{h-12}" font-size="11" fill="{t["muted"]}">'
                     f'{first.strftime("%b")}</text>')
            last_month = first.month
    s.append("</g></svg>")
    return "".join(s)


def recent_block(user: dict, n: int = 5) -> str:
    lines = []
    for r in user["repositories"]["nodes"]:
        if r["name"].lower() in {user["login"].lower(), f"{user['login'].lower()}.github.io"}:
            continue
        desc = (r["description"] or "").strip().rstrip(".")
        lang = r["primaryLanguage"]["name"] if r["primaryLanguage"] else ""
        pushed = r["pushedAt"][:10]
        meta = ", ".join(x for x in (lang, f"updated {pushed}") if x)
        lines.append(f"- [**{r['name']}**]({r['url']})" + (f": {desc}" if desc else "") + f" <sub>({meta})</sub>")
        if len(lines) == n:
            break
    return "\n".join(lines)


def update_readme(block: str) -> None:
    p = ROOT / "README.md"
    text = p.read_text()
    new = re.sub(r"<!-- RECENT:START -->.*?<!-- RECENT:END -->",
                 lambda m: "<!-- RECENT:START -->\n" + block + "\n<!-- RECENT:END -->", text, flags=re.S)
    if new != text:
        p.write_text(new)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--login", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "bbalog87"))
    ap.add_argument("--data", help="read user data from this JSON file instead of the API (testing)")
    a = ap.parse_args()
    if a.data:
        user = json.loads(Path(a.data).read_text())
    else:
        token = os.environ.get("GITHUB_TOKEN") or sys.exit("GITHUB_TOKEN is not set")
        user = fetch(a.login, token)
    ASSETS.mkdir(exist_ok=True)
    for name, t in THEMES.items():
        (ASSETS / f"stats-{name}.svg").write_text(card_stats(user, t))
        (ASSETS / f"languages-{name}.svg").write_text(card_languages(user, t))
        (ASSETS / f"activity-{name}.svg").write_text(card_activity(user, t))
    update_readme(recent_block(user))
    print(f"{user['repositories']['totalCount']} public repositories, "
          f"{user['contributionsCollection']['contributionCalendar']['totalContributions']} contributions; "
          f"cards written to {ASSETS.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
