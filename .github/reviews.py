"""Show a featured Jellyfin Web review and the latest other review on my GitHub profile."""

import json
import os
import re
import subprocess
from html import escape
from pathlib import Path
from textwrap import wrap
from urllib.parse import urlencode

repo = "jellyfin/jellyfin-web"
featured_pr = 8953
featured_comment = 5068942822
login = os.environ["GITHUB_REPOSITORY_OWNER"]
query = f"repo:{repo} is:pr reviewed-by:{login} -author:{login}"


def api(endpoint, *options):
    return json.loads(subprocess.check_output(["gh", "api", *options, endpoint]))


def latest_review():
    latest = None
    for page in range(1, 11):
        params = urlencode(dict(q=query, sort="updated", order="desc", per_page=100, page=page))
        result = api(f"search/issues?{params}")
        if result["incomplete_results"]:
            raise RuntimeError("Incomplete GitHub search")
        for pr in result["items"]:
            # A PR's last update bounds the submission time of its reviews.
            if latest and pr["updated_at"] < latest[0]:
                return result["total_count"], latest
            if pr["number"] == featured_pr:
                continue
            url = f"repos/{repo}/pulls/{pr['number']}/reviews?per_page=100"
            batches = api(url, "--paginate", "--slurp")
            for batch in batches:
                for review in batch:
                    if (review.get("user") or {}).get("login") != login:
                        continue
                    if review.get("submitted_at") and review["state"] != "PENDING":
                        candidate = (
                            review["submitted_at"], review["id"], pr["number"],
                            pr["title"], review["state"],
                        )
                        if latest is None or candidate[:2] > latest[:2]:
                            latest = candidate
        if len(result["items"]) < 100:
            break
    if not latest:
        raise RuntimeError("No other public review found")
    return result["total_count"], latest


def card(position, label, number, title, anchor, icon):
    title = re.sub(r"\s+\(#\d+\)$", "", " ".join(title.split()))
    lines = wrap(title, width=35, max_lines=2, placeholder="…")
    if len(lines) == 2 and len(lines[1]) < 12:
        lines = wrap(title, width=27, max_lines=2, placeholder="…")
    text = []
    for i, line in enumerate(lines):
        y = (48 if len(lines) > 1 else 55) + i * 17
        length = sum(14 if ord(c) > 255 or c in "MW@" else 9 if c.isupper() else 4 if c in " .iltr" else 8 for c in line)
        fit = ' textLength="240" lengthAdjust="spacingAndGlyphs"' if length > 240 else ''
        text.append(f'<text x="80" y="{y}" class="heading"{fit}>{escape(line)}</text>')

    file = f"review-{position}.svg"
    Path(file).write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" width="336" height="80" viewBox="0 0 336 80" role="img" aria-labelledby="title">
  <title id="title">{escape(title)} · Jellyfin Web #{number}</title>
  <style>
    .edge{{stroke:#d1d9e0}}.heading{{fill:#1f2328}}.sub{{fill:#59636e}}.icon{{stroke:#5964bd}}.wash{{fill:#f1f3fd}}
    @media(prefers-color-scheme:dark){{
      .edge{{stroke:#3d444d}}.heading{{fill:#f0f6fc}}.sub{{fill:#a5aeb9}}.icon{{stroke:#afb8ff}}.wash{{fill:#222840}}
    }}
    text{{font:12px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
    .heading{{font-weight:600;font-size:14px}}
  </style>
  <rect x=".5" y=".5" width="335" height="79" rx="9" class="edge" fill="none"/>
  <rect x="16" y="16" width="48" height="48" rx="12" class="wash"/>
  <g class="icon" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none">
    {icon}
  </g>
  <text x="80" y="{28 if len(lines) > 1 else 34}" class="sub">{label} · #{number}</text>
  {"".join(text)}
</svg>
""")
    url = f"https://github.com/{repo}/pull/{number}#{anchor}"
    print(f"{label} #{number}: {url}")
    alt = re.sub(r"[^\w ,.-]", "", title)
    return f"[![{alt}, {label.lower()} #{number}]({file})]({url})"


count, (_, review_id, number, title, state) = latest_review()
featured = card(
    1, "Featured review", featured_pr, "Stalled image requests",
    f"discussion_r{featured_comment}",
    """<rect x="27" y="30" width="22" height="18" rx="3"/>
    <circle cx="34" cy="36" r="1.5"/>
    <path d="m28 45 6-5 4 3 5-5 6 6"/>
    <path d="M53 34v14a4 4 0 0 1-4 4H31" opacity=".55"/>""",
)
symbol = '<path d="m34 40 4 4 8-8"/>' if state == "APPROVED" else '<path d="M34 37h12m-12 5h7"/>'
latest = card(
    2, "Latest review", number, title, f"pullrequestreview-{review_id}",
    '<path d="M31 29h18a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H38l-7 5v-5a3 3 0 0 1-3-3V32a3 3 0 0 1 3-3Z"/>' + symbol,
)
readme = Path("README.md")
body = re.sub(r"\d+ pull requests reviewed", f"{count} pull requests reviewed", readme.read_text())
cards = f"{featured}&emsp;&thinsp;{latest}"
row = r"(?m)^\[!\[.*\.svg\)\]\(https://github.com/jellyfin/jellyfin-web/pull/.*$"
body, changed = re.subn(row, cards, body)
if changed != 1:
    raise RuntimeError("Expected one row of review cards")
readme.write_text(body)
