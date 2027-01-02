"""Show the latest Jellyfin Web activity on my GitHub profile."""

import hashlib
import json
import os
import re
import subprocess
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode

repo = "jellyfin/jellyfin-web"
login = os.environ["GITHUB_REPOSITORY_OWNER"]
reviewed = f"is:pr reviewed-by:{login} -author:{login}"
authored = f"is:pr author:{login}"
merged = f"is:pr author:{login} is:merged"
opened = f"is:pr author:{login} is:open"
reported = f"is:issue author:{login}"
helped = f'is:issue is:closed -reason:"not planned" commenter:{login} -author:{login}'
involved = f'is:issue (author:{login} OR (is:closed -reason:"not planned" commenter:{login}))'
profile = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
project = f"https://github.com/{repo}"
today = datetime.now(timezone.utc).date()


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


reviews_query = """
query($q: String!, $login: String!, $cursor: String) {
  search(query: $q, type: ISSUE, first: 100, after: $cursor) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        number
        title
        reviews(last: 100, author: $login, states: [COMMENTED, CHANGES_REQUESTED, APPROVED]) {
          nodes { databaseId state submittedAt }
        }
      }
    }
  }
}
"""


def review_activity():
    latest = {}
    approvals = []
    earliest = None
    cursor = None
    total = 0
    for _ in range(10):
        options = ["-f", f"query={reviews_query}", "-f", f"q=repo:{repo} {reviewed}", "-f", f"login={login}"]
        if cursor:
            options += ["-f", f"cursor={cursor}"]
        response = api("graphql", *options)
        if response.get("errors"):
            raise RuntimeError(response["errors"][0]["message"])
        result = response["data"]["search"]
        total = result["issueCount"]
        for pr in result["nodes"]:
            if not pr:
                continue
            reviews = [r for r in pr["reviews"]["nodes"] if r and r.get("submittedAt")]
            for review in reviews:
                when = review["submittedAt"]
                if not earliest or when < earliest:
                    earliest = when
                label = "approved" if review["state"] == "APPROVED" else "reviewed"
                event = Activity(when, label, pr["number"], pr["title"],
                                 f"#pullrequestreview-{review['databaseId']}")
                if label not in latest or event.date >= latest[label].date:
                    latest[label] = event
            decisions = [r for r in reviews if r["state"] != "COMMENTED"]
            if decisions:
                last = max(decisions, key=lambda r: (r["submittedAt"], r["databaseId"]))
                if last["state"] == "APPROVED":
                    approvals.append(Activity(last["submittedAt"], "approved", pr["number"], pr["title"],
                                              f"#pullrequestreview-{last['databaseId']}"))
        if not result["pageInfo"]["hasNextPage"]:
            if total > 1000:
                raise RuntimeError("Search exceeded GitHub's result limit")
            return total, latest.values(), newest(approvals), earliest
        cursor = result["pageInfo"]["endCursor"]
    raise RuntimeError("Search exceeded GitHub's result limit")


def merge_date(pr):
    return pr["pull_request"].get("merged_at") or api(f"repos/{repo}/pulls/{pr['number']}")["merged_at"]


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
            date_str = merge_date(pr)
            if date_str and (not latest or date_str > latest.date):
                latest = Activity(date_str, "merged", pr["number"], pr["title"])
        if len(result["items"]) < 100:
            break
    return result["total_count"], latest


def latest_pulls():
    count, latest_merge = latest_merge_event()
    events = [latest_merge] if latest_merge else []
    open_prs = search(opened, sort="created", limit=1)
    for pr in open_prs["items"]:
        events.append(Activity(pr["created_at"], "opened", pr["number"], pr["title"]))
    return count, open_prs["total_count"], events


tones = {
    "blue": ("#0969da", "#ddf4ff", "#4493f8", "#13233a"),
    "green": ("#1a7f37", "#dafbe1", "#3fb950", "#12281c"),
    "purple": ("#8250df", "#fbefff", "#ab7df8", "#221a35"),
    "neutral": ("#1f2328", "#f6f8fa", "#f0f6fc", "#151b23"),
}

card_styles = {
    "approved": ("Approved", "green"),
    "reviewed": ("Reviewed", "blue"),
    "opened": ("PR opened", "green"),
    "merged": ("PR merged", "purple"),
    "reported": ("Issue opened", "green"),
    "closed": ("Issue helped", "purple"),
}

bubble = '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'
icons = {
    "approved": bubble + '<path d="m9 10 2 2 4-4"/>',
    "reviewed": bubble + '<path d="M8 9h8M8 13h5"/>',
    "opened": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="18" r="3"/><path d="M6 9v6m12 0V9a3 3 0 0 0-3-3h-3m3-3-3 3 3 3"/>',
    "merged": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="15" r="3"/><path d="M6 9v6m0-6c0 4 4 6 9 6"/>',
    "reported": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2" fill="currentColor" stroke="none"/>',
    "closed": '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-4.5"/>',
}


def link_text(title):
    return re.sub(r"[\\[\]*_`~<>&@]", lambda m: f"&#{ord(m[0])};", " ".join(title.split()))


def text_width(text):
    return sum(12.5 if ord(c) > 255 or c in "MW@" else 8.8 if c.isupper() else 4.0 if c in " .,:;!'ilrt|/" else 7.4 for c in text)


def wrap_title(title, max_width=246):
    words = title.split()
    lines = []
    current = ""
    for i, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        if not current or text_width(candidate) <= max_width:
            current = candidate
        elif len(lines) == 0:
            lines.append(current)
            current = word
        else:
            truncated = current
            while truncated and text_width(truncated + "…") > max_width:
                truncated = truncated[:-1].rstrip()
            lines.append(truncated + "…")
            return lines
    if current:
        if text_width(current) > max_width:
            while current and text_width(current + "…") > max_width:
                current = current[:-1].rstrip()
            current += "…"
        lines.append(current)
    return lines


def short_date(iso):
    when = date.fromisoformat(iso[:10])
    fmt = "%b %-d" if when.year == today.year else "%b %-d, %Y"
    return when.strftime(fmt)


def format_rate(count, earliest_iso):
    if count == 0:
        return "0 per day"
    days = max(1, (today - date.fromisoformat(earliest_iso[:10])).days + 1) if earliest_iso else 1
    rate = count / days
    text = f"{rate:.1f}".rstrip("0").rstrip(".")
    return "<0.1 per day" if text == "0" else f"{text} per day"


def image_url(file):
    version = hashlib.sha256(Path(file).read_bytes()).hexdigest()[:12]
    return f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/main/{file}?v={version}"


def image_link(file, alt, url):
    return f"[![{link_text(alt)}]({image_url(file)})]({url})"


def kpi_image(file, width, height, *lines, tone="neutral", alt="", url=None, align="top", anchor="middle"):
    """Draw text, centred by default. Without a url the named anchor stops GitHub linking the image to itself."""
    light_fg, _, dark_fg, _ = tones[tone]
    x = {"start": 0, "middle": width / 2, "end": width}[anchor]
    text = "".join(f'\n  <text x="{x:g}" y="{y}" class="{kind}">{escape(str(value))}</text>' for y, kind, value in lines)
    Path(file).write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <style>
    .num{{fill:{light_fg}}}.label{{fill:#1f2328}}.sub{{fill:#59636e}}
    @media(prefers-color-scheme:dark){{
      .num{{fill:{dark_fg}}}.label{{fill:#f0f6fc}}.sub{{fill:#9198a1}}
    }}
    text{{font:11px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;text-anchor:{anchor}}}
    .num{{font-weight:700;font-size:22px}}
    .label{{font-weight:600;font-size:12px}}
  </style>{text}
</svg>
""")
    link = f'href="{escape(url)}"' if url else 'name="kpi"'
    return f'<a {link}><img src="{image_url(file)}" alt="{escape(alt)}" align="{align}"></a>'


def kpi_gap(width, height):
    return kpi_image(f"kpi-gap-{width}x{height}.svg", width, height)


def kpi_box(name, value, label, tone, url, *details):
    """Draw one box where only the text is clickable. Each detail is (text, url or None)."""
    inner = 152  # GitHub's <kbd> adds 5px of padding and border on each side.
    width = 2 * round(len(label) * 3.3 + 5)
    side = (inner - width) // 2
    main = kpi_image(f"{name}.svg", width, 40, (19, "num", value), (37, "label", label), tone=tone, alt=f"{value} {label}", url=url)
    widths = [2 * round(len(text) * 2.8 + 2) for text, _ in details]
    dot = 10
    side_detail = (inner - sum(widths) - dot * (len(details) - 1)) // 2
    anchors = ("end", "start") if len(details) == 2 else ("middle",)
    texts = [
        kpi_image(f"{name}-{index}.svg", width, 18, (13, "sub", text), alt=text, url=target, anchor=anchor)
        for index, ((text, target), width, anchor) in enumerate(zip(details, widths, anchors), 1)
    ]
    separator = kpi_image("kpi-dot.svg", dot, 18, (13, "sub", "·"), alt="·") if len(details) > 1 else ""
    return (f"<kbd>{kpi_gap(inner, 10)}<br>{kpi_gap(side, 40)}{main}{kpi_gap(side, 40)}<br>"
            f"{kpi_gap(side_detail, 26)}{separator.join(texts)}{kpi_gap(side_detail, 26)}</kbd>")


def card(file, event):
    when, label, number, title, _ = event
    caption, tone = card_styles[label]
    light_fg, light_wash, dark_fg, dark_wash = tones[tone]
    title = re.sub(r"\s+\(#\d+\)$", "", " ".join(title.split()))
    lines = wrap_title(title)
    date_label = short_date(when)
    text = []
    for i, line in enumerate(lines):
        y = (48 if len(lines) > 1 else 55) + i * 17
        text.append(f'<text x="62" y="{y}" class="heading">{escape(line)}</text>')

    Path(file).write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" width="332" height="84" viewBox="0 0 332 84" role="img" aria-labelledby="title">
  <title id="title">{escape(title)} · Jellyfin Web #{number}</title>
  <style>
    .edge{{stroke:#d1d9e0}}.heading{{fill:#1f2328}}.sub{{fill:#59636e}}.tag{{fill:{light_fg}}}.icon{{stroke:{light_fg};color:{light_fg}}}.wash{{fill:{light_wash}}}
    @media(prefers-color-scheme:dark){{
      .edge{{stroke:#3d444d}}.heading{{fill:#f0f6fc}}.sub{{fill:#9198a1}}.tag{{fill:{dark_fg}}}.icon{{stroke:{dark_fg};color:{dark_fg}}}.wash{{fill:{dark_wash}}}
    }}
    text{{font:11.5px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
    .tag{{font-weight:600}}
    .heading{{font-weight:600;font-size:13px}}
  </style>
  <rect x=".5" y=".5" width="331" height="83" rx="9" class="edge" fill="none"/>
  <rect x="14" y="24" width="36" height="36" rx="8" class="wash"/>
  <g transform="translate(23 33) scale(0.75)" class="icon" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" fill="none">
    {icons[label]}
  </g>
  <text x="62" y="{28 if len(lines) > 1 else 34}"><tspan class="tag">{escape(caption)}</tspan><tspan class="sub"> · #{number}</tspan></text>
  <text x="318" y="{28 if len(lines) > 1 else 34}" text-anchor="end" class="sub">{escape(date_label)}</text>
  {"".join(text)}
</svg>
""")
    return image_link(file, f"{title}, {caption.lower()} #{number}", event.url)


def newest(events):
    return sorted(events, key=lambda event: event.date, reverse=True)


def card_row(prefix, events):
    cards = [card(f"{prefix}-{i}.svg", event) for i, event in enumerate(newest(events)[:2], 1)]
    return "&ensp;".join(cards)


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
legacy_row = r"(?m)^(?:\*\*\[Jellyfin Web\].*|\[\d+ .*↗\]\(https://github\.com/.*)\n\n\[!\[.*$"
current_row = r"(?m)^(?:#### Latest activity|\[!\[.*|<kbd>.*)\s*$"
stripped = body.removeprefix(heading)
legacy_remaining, legacy_count = re.subn(legacy_row, "", stripped)
current_remaining, current_count = re.subn(current_row, "", stripped)
if not ((legacy_count in (3, 4) and not legacy_remaining.strip())
        or (current_count >= 4 and not current_remaining.strip())):
    raise RuntimeError("Unexpected profile content")

review_count, reviews, approvals, earliest_review = review_activity()
merge_count, open_count, pulls = latest_pulls()
closed = newest(closed_issues())
helped_count = search(helped, limit=1)["total_count"]
reports = search(reported, sort="created", limit=1)
issues = closed[:1] + [Activity(i["created_at"], "reported", i["number"], i["title"]) for i in reports["items"]]

details = f"{profile}/blob/main/.github/activity.md"
approval_pct = round(len(approvals) / review_count * 100) if review_count else 0
for stale in Path().glob("kpi-*.svg"):
    stale.unlink()
# An invisible tall image keeps rows of boxes apart when they wrap on phones.
strut = kpi_image("kpi-strut.svg", 0.1, 94, align="middle")
kpis = f"{strut}&ensp;".join([
    kpi_box("kpi-1", review_count, "PRs reviewed", "blue", search_link(reviewed), (format_rate(review_count, earliest_review), None)),
    kpi_box("kpi-2", len(approvals), "Approved", "green", f"{details}#approvals", (f"{approval_pct}% of reviewed", None)),
    kpi_box("kpi-3", merge_count + open_count, "PRs authored", "purple", search_link(authored),
            (f"{merge_count} merged", search_link(merged)), (f"{open_count} open", search_link(opened))),
    kpi_box("kpi-4", helped_count + reports["total_count"], "Issues", "neutral", search_link(involved),
            (f"{helped_count} helped", search_link(helped)), (f"{reports['total_count']} opened", search_link(reported))),
]) + strut

sections = [
    heading,
    kpis,
    "#### Latest activity",
    card_row("review", reviews),
    card_row("pull", pulls),
    card_row("issue", issues),
]
readme.write_text("\n\n".join(sections) + "\n")
Path(".github/activity.md").write_text(
    f"# [Jellyfin Web]({project})\n\n"
    + history("Approvals", approvals) + "\n\n" + history("Issue comments", closed) + "\n"
)
