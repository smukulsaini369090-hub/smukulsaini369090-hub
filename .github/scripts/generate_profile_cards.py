"""Generate crisp XML-validated GitHub Stats & Top Languages SVGs via GitHub GraphQL API."""

from __future__ import annotations

import argparse
import html
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        stargazerCount
        forkCount
        defaultBranchRef {
          target {
            ... on Commit {
              history {
                totalCount
              }
            }
          }
        }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
      }
    }
  }
}
"""


def fetch_github_stats(username: str, token: str) -> dict[str, Any]:
    payload = json.dumps(
        {"query": GRAPHQL_QUERY, "variables": {"login": username}}
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-svg-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")
    return data["data"]["user"]


def compute_summary(user_data: dict[str, Any]) -> tuple[dict[str, int], list[tuple[str, str, int, float]]]:
    repos_info = user_data["repositories"]
    nodes = repos_info.get("nodes") or []
    contrib = user_data["contributionsCollection"]

    total_stars = sum(int(n.get("stargazerCount") or 0) for n in nodes)
    total_forks = sum(int(n.get("forkCount") or 0) for n in nodes)
    branch_commits = 0
    lang_totals: dict[str, int] = {}
    lang_colors: dict[str, str] = {}

    for node in nodes:
        ref = node.get("defaultBranchRef") or {}
        target = ref.get("target") or {}
        hist = target.get("history") or {}
        branch_commits += int(hist.get("totalCount") or 0)
        for edge in (node.get("languages") or {}).get("edges") or []:
            sz = int(edge.get("size") or 0)
            lang = edge.get("node") or {}
            name = str(lang.get("name") or "").strip()
            color = str(lang.get("color") or "#38bdf8").strip()
            if name and sz > 0:
                lang_totals[name] = lang_totals.get(name, 0) + sz
                lang_colors[name] = color

    stats = {
        "total_contributions": int(contrib["contributionCalendar"]["totalContributions"]),
        "commits": max(branch_commits, int(contrib.get("totalCommitContributions") or 0)),
        "repos": int(repos_info.get("totalCount") or len(nodes)),
        "stars": total_stars,
        "prs_issues": int(contrib.get("totalPullRequestContributions") or 0)
        + int(contrib.get("totalIssueContributions") or 0),
        "forks": total_forks,
    }

    total_bytes = sum(lang_totals.values()) or 1
    sorted_langs = sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)[:8]
    langs_out = [
        (name, lang_colors[name], sz, (sz / total_bytes) * 100.0)
        for name, sz in sorted_langs
    ]
    return stats, langs_out


def render_stats_svg(username: str, stats: dict[str, int], *, display_name: str = "") -> str:
    safe_label = html.escape((display_name or username).strip() or username, quote=True)
    safe_user = html.escape(username, quote=True)
    rows = [
        ("Total Contributions (1y):", str(stats["total_contributions"]), "#38bdf8"),
        ("Total Repository Commits:", str(stats["commits"]), "#7aa2f7"),
        ("Public Repositories:", str(stats["repos"]), "#a78bfa"),
        ("Stars Earned:", str(stats["stars"]), "#fbbf24"),
        ("PRs &amp; Issues:", str(stats["prs_issues"]), "#34d399"),
    ]
    rows_svg: list[str] = []
    for idx, (label, val, dot) in enumerate(rows):
        y = 70 + idx * 24
        rows_svg.append(
            f'<circle cx="28" cy="{y - 4}" r="3.5" fill="{dot}" />'
            f'<text x="42" y="{y}" class="k">{label}</text>'
            f'<text x="290" y="{y}" text-anchor="end" class="v">{html.escape(val)}</text>'
        )

    ring_r = 34
    ring_c = 2 * 3.1415926 * ring_r
    fill_ratio = min(0.92, max(0.35, stats["commits"] / 150.0))
    dash_on = round(ring_c * fill_ratio, 1)
    dash_off = round(ring_c - dash_on, 1)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" role="img" aria-label="GitHub Stats for {safe_user}">
  <defs>
    <linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38bdf8" />
      <stop offset="100%" stop-color="#a78bfa" />
    </linearGradient>
    <style>
      .h {{ font: 700 17px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #38bdf8; }}
      .sub {{ font: 500 11px "SFMono-Regular", Consolas, monospace; fill: #64748b; }}
      .k {{ font: 600 13px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #c0caf5; }}
      .v {{ font: 700 14px "SFMono-Regular", Consolas, monospace; fill: #f8fafc; }}
      .ringScore {{ font: 800 20px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #f8fafc; }}
      .ringLbl {{ font: 600 10px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #94a3b8; }}
    </style>
  </defs>
  <rect x="0.5" y="0.5" width="494" height="194" rx="10" fill="#0d1117" stroke="#1e293b" />
  <text x="24" y="34" class="h">{safe_label}&#39;s GitHub Stats</text>
  <text x="24" y="48" class="sub">@{safe_user} · LIVE GRAPHQL SNAPSHOT</text>
  {"".join(rows_svg)}
  <g transform="translate(402, 108)">
    <circle cx="0" cy="0" r="{ring_r}" fill="none" stroke="#1e293b" stroke-width="7" />
    <circle cx="0" cy="0" r="{ring_r}" fill="none" stroke="url(#ringGrad)" stroke-width="7" stroke-linecap="round" stroke-dasharray="{dash_on} {dash_off}" transform="rotate(-90)" />
    <text x="0" y="-2" text-anchor="middle" dominant-baseline="middle" class="ringScore">{stats["commits"]}</text>
    <text x="0" y="15" text-anchor="middle" dominant-baseline="middle" class="ringLbl">COMMITS</text>
  </g>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_top_langs_svg(langs: list[tuple[str, str, int, float]]) -> str:
    bar_x = 24.0
    bar_w = 447.0
    bar_parts: list[str] = []
    cur_x = bar_x
    for idx, (_name, color, _sz, pct) in enumerate(langs):
        seg_w = (pct / 100.0) * bar_w
        if idx == len(langs) - 1:
            seg_w = max(0.0, bar_x + bar_w - cur_x)
        if seg_w > 0.4:
            bar_parts.append(
                f'<rect x="{cur_x:.2f}" y="60" width="{seg_w:.2f}" height="10" fill="{html.escape(color, quote=True)}" />'
            )
            cur_x += seg_w

    legend_parts: list[str] = []
    for idx, (name, color, _sz, pct) in enumerate(langs):
        col = idx % 2
        row = idx // 2
        lx = 28 + col * 230
        ly = 96 + row * 24
        safe_name = html.escape(name, quote=True)
        legend_parts.append(
            f'<circle cx="{lx}" cy="{ly - 4}" r="5" fill="{html.escape(color, quote=True)}" '
            f'stroke="#334155" stroke-width="0.8" />'
            f'<text x="{lx + 12}" y="{ly}" class="lang">{safe_name} <tspan class="pct">{pct:.2f}%</tspan></text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" role="img" aria-label="Most Used Languages">
  <defs>
    <clipPath id="barClip">
      <rect x="24" y="60" width="447" height="10" rx="5" />
    </clipPath>
    <style>
      .h {{ font: 700 17px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #38bdf8; }}
      .sub {{ font: 500 11px "SFMono-Regular", Consolas, monospace; fill: #64748b; }}
      .lang {{ font: 600 12.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; fill: #c0caf5; }}
      .pct {{ font: 500 12px "SFMono-Regular", Consolas, monospace; fill: #94a3b8; }}
    </style>
  </defs>
  <rect x="0.5" y="0.5" width="494" height="194" rx="10" fill="#0d1117" stroke="#1e293b" />
  <text x="24" y="34" class="h">Most Used Languages</text>
  <text x="24" y="48" class="sub">ACROSS OWNED PUBLIC REPOSITORIES</text>
  <g clip-path="url(#barClip)">
    <rect x="24" y="60" width="447" height="10" fill="#1e293b" />
    {"".join(bar_parts)}
  </g>
  {"".join(legend_parts)}
</svg>
"""
    ET.fromstring(svg)
    return svg


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate GitHub profile stats & language SVGs")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", default="")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("GITHUB_TOKEN environment variable is required")

    user_data = fetch_github_stats(args.username, token)
    stats, langs = compute_summary(user_data)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "github-stats.svg").write_text(
        render_stats_svg(args.username, stats, display_name=args.display_name),
        encoding="utf-8",
    )
    (out / "top-langs.svg").write_text(render_top_langs_svg(langs), encoding="utf-8")
    print(f"Wrote {out / 'github-stats.svg'} and {out / 'top-langs.svg'}")


if __name__ == "__main__":
    main()
