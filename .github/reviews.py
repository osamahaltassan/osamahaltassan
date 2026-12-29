"""Show the latest published Jellyfin Web reviews on my GitHub profile."""

import hashlib
import json
import os
import re
import subprocess
from html import escape
from pathlib import Path
from textwrap import wrap
from urllib.parse import urlencode

repo = "jellyfin/jellyfin-web"
login = os.environ["GITHUB_REPOSITORY_OWNER"]
query = f"repo:{repo} is:pr reviewed-by:{login} -author:{login}"


def api(endpoint, *options):
    return json.loads(subprocess.check_output(["gh", "api", *options, endpoint]))


def latest_reviews():
    latest = []
    for page in range(1, 11):
        params = urlencode(dict(q=query, sort="updated", order="desc", per_page=100, page=page))
        result = api(f"search/issues?{params}")
        if result["incomplete_results"]:
            raise RuntimeError("Incomplete GitHub search")
        for pr in result["items"]:
            # A PR's last update bounds the submission time of its reviews.
            if len(latest) == 2 and pr["updated_at"] < latest[-1][0]:
                return result["total_count"], latest
            url = f"repos/{repo}/pulls/{pr['number']}/reviews?per_page=100"
            batches = api(url, "--paginate", "--slurp")
            published = []
            for batch in batches:
                for review in batch:
                    if (review.get("user") or {}).get("login") != login:
                        continue
                    if review.get("submitted_at") and review["state"] != "PENDING":
                        published.append((
                            review["submitted_at"], review["id"], pr["number"],
                            pr["title"], review["state"],
                        ))
            if published:
                latest = sorted([*latest, max(published)], reverse=True)[:2]
        if len(result["items"]) < 100:
            break
    if len(latest) < 2:
        raise RuntimeError("Fewer than two public reviews returned")
    return result["total_count"], latest


def card(position, review):
    _, review_id, number, title, state = review
    title = re.sub(r"\s+\(#\d+\)$", "", " ".join(title.split()))
    lines = wrap(title, width=35, max_lines=2, placeholder="…")
    if len(lines) == 2 and len(lines[1]) < 12:
        lines = wrap(title, width=27, max_lines=2, placeholder="…")
    label = "Approved" if state == "APPROVED" else "Reviewed"
    icon = '<path d="m34 40 4 4 8-8"/>' if state == "APPROVED" else '<path d="M34 37h12m-12 5h7"/>'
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
    <path d="M31 29h18a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H38l-7 5v-5a3 3 0 0 1-3-3V32a3 3 0 0 1 3-3Z"/>
    {icon}
  </g>
  <text x="80" y="{28 if len(lines) > 1 else 34}" class="sub">{label} · #{number}</text>
  {"".join(text)}
</svg>
""")
    url = f"https://github.com/{repo}/pull/{number}#pullrequestreview-{review_id}"
    print(f"{label} #{number}: {url}")
    alt = re.sub(r"[^\w ,.-]", "", title)
    version = hashlib.sha256(Path(file).read_bytes()).hexdigest()[:12]
    image = f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/main/{file}?v={version}"
    return f"[![{alt}, {label.lower()} #{number}]({image})]({url})"


count, reviews = latest_reviews()
readme = Path("README.md")
body = re.sub(r"\d+ pull requests reviewed", f"{count} pull requests reviewed", readme.read_text())
cards = "&emsp;&thinsp;".join(card(i, review) for i, review in enumerate(reviews, start=1))
row = r"(?m)^\[!\[.*\.svg(?:\?v=[0-9a-f]+)?\)\]\(https://github.com/jellyfin/jellyfin-web/pull/.*$"
body, changed = re.subn(row, cards, body)
if changed != 1:
    raise RuntimeError("Expected one row of review cards")
readme.write_text(body)
