"""Show the latest Jellyfin Web activity on my GitHub profile."""

import hashlib
import json
import os
import re
import subprocess
from datetime import date
from functools import cache
from html import escape
from pathlib import Path
from textwrap import wrap
from typing import NamedTuple
from urllib.parse import urlencode

repo = "jellyfin/jellyfin-web"
login = os.environ["GITHUB_REPOSITORY_OWNER"]
reviewed = f"is:pr reviewed-by:{login} -author:{login}"
merged = f"is:pr author:{login} is:merged"
opened = f"is:pr author:{login} is:open"
reported = f"is:issue author:{login}"
helped = f"is:issue is:closed commenter:{login} -author:{login}"
profile = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
project = f"https://github.com/{repo}"


class Activity(NamedTuple):
    """A public event linked to its review, pull request, issue or comment."""

    date: str
    label: str
    number: int
    title: str
    anchor: str = ""

    @property
    def url(self):
        resource = "issues" if self.label in ("reported", "closed") else "pull"
        return f"{project}/{resource}/{self.number}{self.anchor}"


def api(endpoint, *options):
    return json.loads(subprocess.check_output(["gh", "api", *options, endpoint]))


def search(query, page=1, sort="updated", limit=100):
    params = urlencode(dict(q=f"repo:{repo} {query}", sort=sort, order="desc", per_page=limit, page=page))
    result = api(f"search/issues?{params}")
    if result["incomplete_results"]:
        raise RuntimeError("Incomplete GitHub search")
    return result


def results(query):
    for page in range(1, 11):
        result = search(query, page)
        yield from result["items"]
        if len(result["items"]) < 100 or page * 100 >= result["total_count"]:
            return
    raise RuntimeError("Search exceeded GitHub's result limit")


def contributions(path):
    for batch in api(f"repos/{repo}/{path}?per_page=100", "--paginate", "--slurp"):
        for entry in batch:
            if (entry.get("user") or {}).get("login") == login:
                yield entry


@cache
def reviews_for(number):
    return [entry for entry in contributions(f"pulls/{number}/reviews")
            if entry.get("submitted_at") and entry["state"] in ("COMMENTED", "CHANGES_REQUESTED", "APPROVED")]


def latest_reviews():
    latest = {}
    for page in range(1, 11):
        result = search(reviewed, page)
        for pr in result["items"]:
            if len(latest) == 2 and pr["updated_at"] < min(item.date for item in latest.values()):
                return result["total_count"], latest.values()
            for review in reviews_for(pr["number"]):
                label = "approved" if review["state"] == "APPROVED" else "reviewed"
                event = Activity(review["submitted_at"], label, pr["number"], pr["title"],
                                 f"#pullrequestreview-{review['id']}")
                if label not in latest or event.date >= latest[label].date:
                    latest[label] = event
        if len(result["items"]) < 100:
            break
    return result["total_count"], latest.values()


def merge_date(pr):
    return pr["pull_request"].get("merged_at") or api(f"repos/{repo}/pulls/{pr['number']}")["merged_at"]


def merged_approvals():
    for pr in results(f"{reviewed} is:merged"):
        merged_at = merge_date(pr)
        if not merged_at:
            continue
        decisions = [r for r in reviews_for(pr["number"])
                     if r["state"] != "COMMENTED" and r["submitted_at"] <= merged_at]
        if decisions:
            last = max(decisions, key=lambda r: (r["submitted_at"], r["id"]))
            if last["state"] == "APPROVED":
                yield Activity(merged_at, "accepted", pr["number"], pr["title"],
                               f"#pullrequestreview-{last['id']}")


def closed_issues():
    for issue in results(helped):
        closed = issue.get("closed_at")
        if not closed:
            continue
        comments = contributions(f"issues/{issue['number']}/comments")
        last = max((c for c in comments if c["created_at"] < closed and c.get("body", "").strip()),
                   key=lambda c: c["created_at"], default=None)
        if last:
            yield Activity(closed, "closed", issue["number"], issue["title"], f"#issuecomment-{last['id']}")


def latest_merge_event():
    latest = None
    for page in range(1, 11):
        result = search(merged, page)
        for pr in result["items"]:
            if latest and pr["updated_at"] < latest.date:
                return result["total_count"], latest
            date = merge_date(pr)
            if date and (not latest or date > latest.date):
                latest = Activity(date, "merged", pr["number"], pr["title"])
        if len(result["items"]) < 100:
            break
    return result["total_count"], latest


def latest_pulls():
    count, latest_merge = latest_merge_event()
    events = [latest_merge] if latest_merge else []
    for pr in search(opened, sort="created", limit=1)["items"]:
        events.append(Activity(pr["created_at"], "opened", pr["number"], pr["title"]))
    return count, events


bubble = '<path d="M31 29h18a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H38l-7 5v-5a3 3 0 0 1-3-3V32a3 3 0 0 1 3-3Z"/>'
icons = {
    "reported": '<circle cx="40" cy="40" r="12"/><circle cx="40" cy="40" r="2" fill="#858cdc"/>',
    "closed": '<circle cx="40" cy="40" r="12"/><path d="m34 40 4 4 8-8"/>',
    "accepted": '<circle cx="31" cy="30" r="3"/><circle cx="31" cy="50" r="3"/><path d="M31 33v14m6-7 5 5 10-11"/>',
    "reviewed": bubble + '<path d="M34 37h12m-12 5h7"/>',
    "approved": bubble + '<path d="m34 40 4 4 8-8"/>',
    "opened": '<circle cx="32" cy="30" r="3"/><circle cx="32" cy="50" r="3"/><circle cx="48" cy="50" r="3"/><path d="M32 33v14m16 0V35a5 5 0 0 0-5-5h-5m4-4-4 4 4 4"/>',
    "merged": '<circle cx="32" cy="30" r="3"/><circle cx="32" cy="50" r="3"/><circle cx="49" cy="43" r="3"/><path d="M32 33v14m0-14c0 7 7 10 14 10"/>',
}


def link_text(title):
    return re.sub(r"[\\[\]*_`~<>&@]", lambda m: f"&#{ord(m[0])};", " ".join(title.split()))


def card(file, event):
    when, label, number, title, _ = event
    caption = "Latest opened" if label == "reported" else f"Latest {label}"
    if label == "accepted":
        caption = date.fromisoformat(when[:10]).strftime("Merged %b %-d, %Y")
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
    {icons[label]}
  </g>
  <text x="80" y="{28 if len(lines) > 1 else 34}" class="sub">{caption} · #{number}</text>
  {"".join(text)}
</svg>
""")
    alt = link_text(title)
    version = hashlib.sha256(Path(file).read_bytes()).hexdigest()[:12]
    image = f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/main/{file}?v={version}"
    return f"[![{alt}, {caption.lower()} #{number}]({image})]({event.url})"


def newest(events):
    return sorted(events, key=lambda event: event.date, reverse=True)


def section(prefix, heading, events):
    cards = [card(f"{prefix}-{i}.svg", event) for i, event in enumerate(newest(events)[:2], 1)]
    return heading + "\n\n" + "&emsp;&thinsp;".join(cards)


def count_link(count, noun, phrase, url):
    return f"[{count} {noun}{'' if count == 1 else 's'} {phrase} ↗]({url})"


def search_link(query):
    tab = "issues" if query.startswith("is:issue") else "pulls"
    return f"{project}/{tab}?{urlencode({'q': query})}"


def history(title, events):
    lines = [f"## {title}", ""]
    for event in events:
        name = link_text(event.title)
        lines.append(f"- {event.date[:10]} · [#{event.number} {name}]({event.url})")
    return "\n".join(lines)


readme = Path("README.md")
body = readme.read_text()
heading = f"### [Jellyfin Web]({project})"
row = r"(?m)^(?:\*\*\[Jellyfin Web\].*|\[\d+ .*↗\]\(https://github\.com/.*)\n\n\[!\[.*$"
remaining, count = re.subn(row, "", body.removeprefix(heading))
if count not in (2, 4) or remaining.strip():
    raise RuntimeError("Unexpected profile content")

review_count, reviews = latest_reviews()
approvals = newest(merged_approvals())
merge_count, pulls = latest_pulls()
closed = newest(closed_issues())
reports = search(reported, sort="created", limit=1)
issues = closed[:1] + [Activity(i["created_at"], "reported", i["number"], i["title"]) for i in reports["items"]]

details = f"{profile}/blob/main/.github/activity.md"
review_link = count_link(review_count, "pull request", "reviewed", search_link(reviewed))
approval_link = count_link(len(approvals), "merged pull request", "I approved", f"{details}#approvals")
merge_link = count_link(merge_count, "pull request", "merged", search_link(merged))
closed_link = count_link(len(closed), "closed issue", "I helped with", f"{details}#issue-comments")
report_link = count_link(reports["total_count"], "issue", "opened", search_link(reported))

sections = [
    heading,
    section("review", review_link, reviews),
    section("approval", approval_link, approvals),
    section("pull", merge_link, pulls),
    section("issue", f"{closed_link} &nbsp;·&nbsp; {report_link}", issues),
]
readme.write_text("\n\n".join(sections) + "\n")
Path(".github/activity.md").write_text(
    f"# [Jellyfin Web]({project})\n\n"
    + history("Approvals", approvals) + "\n\n" + history("Issue comments", closed) + "\n"
)
