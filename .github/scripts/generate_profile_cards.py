"""Generate dual-theme (dark & light) Apple-HIG telemetry SVGs via GitHub GraphQL API.

Outputs into --out-dir:
- kpi-ribbon-{dark,light}.svg         (4-card Bento KPI summary)
- github-stats-{dark,light}.svg       (repository & contribution telemetry + deployment ring)
- top-langs-{dark,light}.svg          (byte-weighted language bar & legend)
- activity-dashboard-{dark,light}.svg (30-day velocity area chart + streak strip)
- github-stats.svg, top-langs.svg     (dark backwards-compatible aliases)
"""

from __future__ import annotations

import argparse
import html
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        homepageUrl
        isArchived
        stargazerCount
        forkCount
        latestRelease {
          tagName
          publishedAt
        }
        defaultBranchRef {
          target {
            ... on Commit {
              history {
                totalCount
              }
            }
          }
        }
        openPullRequests: pullRequests(states: OPEN) {
          totalCount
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
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg: str
    card_bg: str
    subtle_bg: str
    border: str
    border_opacity: str
    specular: str
    specular_opacity: str
    fg_primary: str
    fg_secondary: str
    fg_muted: str
    accent: str
    accent_soft: str
    status_live: str
    grid: str
    track: str


DARK_PALETTE = ThemePalette(
    name="dark",
    bg="#0b0d12",
    card_bg="#121620",
    subtle_bg="#171c28",
    border="#ffffff",
    border_opacity="0.09",
    specular="#ffffff",
    specular_opacity="0.16",
    fg_primary="#f4f6fa",
    fg_secondary="#c4ccde",
    fg_muted="#94a0b8",
    accent="#6ea8ff",
    accent_soft="#6ea8ff",
    status_live="#4ade80",
    grid="#ffffff",
    track="#232a3a",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    bg="#f6f8fb",
    card_bg="#ffffff",
    subtle_bg="#eff3f8",
    border="#0f172a",
    border_opacity="0.09",
    specular="#ffffff",
    specular_opacity="0.95",
    fg_primary="#0f172a",
    fg_secondary="#334155",
    fg_muted="#556277",
    accent="#1d4ed8",
    accent_soft="#2563eb",
    status_live="#15803d",
    grid="#0f172a",
    track="#e2e8f0",
)

THEMES: tuple[ThemePalette, ...] = (DARK_PALETTE, LIGHT_PALETTE)

# Calibrated overrides for colors that lose contrast on dark obsidian backgrounds
DARK_LANG_OVERRIDES: dict[str, str] = {
    "PowerShell": "#60a5fa",
    "C#": "#8b72f6",
    "CSS": "#a78bfa",
    "Shell": "#4ade80",
}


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


def compute_summary(
    user_data: dict[str, Any],
) -> tuple[dict[str, Any], list[tuple[str, str, int, float]], list[tuple[str, int]]]:
    repos_info = user_data["repositories"]
    nodes = repos_info.get("nodes") or []
    contrib = user_data["contributionsCollection"]

    total_stars = sum(int(n.get("stargazerCount") or 0) for n in nodes)
    total_forks = sum(int(n.get("forkCount") or 0) for n in nodes)
    active_repos = sum(1 for n in nodes if not n.get("isArchived"))
    live_deployments = sum(1 for n in nodes if (n.get("homepageUrl") or "").strip())
    releases = [
        (str(n["name"]), str(n["latestRelease"]["tagName"]), str(n["latestRelease"]["publishedAt"]))
        for n in nodes
        if n.get("latestRelease")
    ]
    releases.sort(key=lambda item: item[2], reverse=True)
    open_prs = sum(int((n.get("openPullRequests") or {}).get("totalCount") or 0) for n in nodes)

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
            color = str(lang.get("color") or "#6ea8ff").strip()
            if name and sz > 0:
                lang_totals[name] = lang_totals.get(name, 0) + sz
                lang_colors[name] = color

    weeks = (contrib.get("contributionCalendar") or {}).get("weeks") or []
    days: list[tuple[str, int]] = [
        (str(d["date"]), int(d["contributionCount"]))
        for w in weeks
        for d in (w.get("contributionDays") or [])
    ]
    active_days = sum(1 for _, c in days if c > 0)

    longest_streak = 0
    run = 0
    for _, count in days:
        if count > 0:
            run += 1
            longest_streak = max(longest_streak, run)
        else:
            run = 0

    rev = list(reversed(days))
    start = 1 if (rev and rev[0][1] == 0) else 0
    current_streak = 0
    for _, count in rev[start:]:
        if count > 0:
            current_streak += 1
        else:
            break

    last_30 = days[-30:]
    last_30_total = sum(c for _, c in last_30)
    peak_day = max((c for _, c in last_30), default=0)

    stats: dict[str, Any] = {
        "total_contributions": int(contrib["contributionCalendar"]["totalContributions"]),
        "commits": max(branch_commits, int(contrib.get("totalCommitContributions") or 0)),
        "repos": int(repos_info.get("totalCount") or len(nodes)),
        "active_repos": active_repos,
        "live_deployments": live_deployments,
        "releases_count": len(releases),
        "latest_release": f"{releases[0][0]} {releases[0][1]}" if releases else "None",
        "stars": total_stars,
        "forks": total_forks,
        "open_prs": open_prs,
        "prs_issues": int(contrib.get("totalPullRequestContributions") or 0)
        + int(contrib.get("totalIssueContributions") or 0),
        "active_days": active_days,
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "last_30_total": last_30_total,
        "peak_day": peak_day,
        "synced_date": datetime.now(timezone.utc).strftime("%b %d, %Y"),
    }

    total_bytes = sum(lang_totals.values()) or 1
    sorted_langs = sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)[:8]
    langs_out = [
        (name, lang_colors[name], sz, (sz / total_bytes) * 100.0)
        for name, sz in sorted_langs
    ]
    return stats, langs_out, last_30


def _card_frame(width: int, height: int, radius: int, palette: ThemePalette) -> str:
    return (
        f'<rect x="0.75" y="0.75" width="{width - 1.5}" height="{height - 1.5}" rx="{radius}" '
        f'fill="{palette.bg}" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" stroke-width="1.5" />'
        f'<line x1="{radius}" y1="1.3" x2="{width - radius}" y2="1.3" '
        f'stroke="{palette.specular}" stroke-opacity="{palette.specular_opacity}" stroke-width="1" />'
    )


def render_kpi_ribbon_svg(stats: dict[str, Any], palette: ThemePalette) -> str:
    width, height = 1004, 108
    gap = 12
    card_w = (width - gap * 3) / 4
    items = [
        ("ACTIVE BUILDS", str(stats["active_repos"]), f"{stats['commits']} branch commits"),
        ("FORMAL RELEASES", str(stats["releases_count"]), str(stats["latest_release"])),
        ("LIVE DEPLOYMENTS", f"{stats['live_deployments']}/{stats['repos']}", "1 profile repo excluded"),
        ("YEARLY ACTIVITY", str(stats["total_contributions"]), f"{stats['active_days']} active days"),
    ]
    tiles: list[str] = []
    for idx, (label, val, sub) in enumerate(items):
        x = idx * (card_w + gap)
        tiles.append(
            f'<g transform="translate({x:.1f}, 0)">'
            f'<rect x="0.75" y="0.75" width="{card_w - 1.5:.1f}" height="{height - 1.5}" rx="16" '
            f'fill="{palette.card_bg}" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" stroke-width="1.5" />'
            f'<line x1="16" y1="1.3" x2="{card_w - 16:.1f}" y2="1.3" stroke="{palette.specular}" stroke-opacity="{palette.specular_opacity}" stroke-width="1" />'
            f'<text x="18" y="29" class="lbl">{html.escape(label)}</text>'
            f'<text x="18" y="64" class="val">{html.escape(val)}</text>'
            f'<text x="18" y="88" class="sub">{html.escape(sub)}</text>'
            f"</g>"
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Repository KPI Summary">
  <style>
    .lbl {{ font: 600 10.5px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; letter-spacing: 0.06em; }}
    .val {{ font: 700 28px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_primary}; }}
    .sub {{ font: 500 12px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_secondary}; }}
  </style>
  {"".join(tiles)}
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_stats_svg(
    username: str,
    stats: dict[str, Any],
    palette: ThemePalette,
    *,
    display_name: str = "",
) -> str:
    safe_label = html.escape((display_name or username).strip() or username, quote=True)
    safe_user = html.escape(username, quote=True)
    rows = [
        ("Contributions (1y)", str(stats["total_contributions"])),
        ("Branch Commits", str(stats["commits"])),
        ("Public Repositories", str(stats["repos"])),
        ("Stars Earned", str(stats["stars"])),
        ("Open PRs (incl. bots)", str(stats["open_prs"])),
    ]
    rows_svg: list[str] = []
    for idx, (label, val) in enumerate(rows):
        y = 82 + idx * 24
        rows_svg.append(
            f'<text x="24" y="{y}" class="k">{label}</text>'
            f'<text x="312" y="{y}" text-anchor="end" class="v">{html.escape(val)}</text>'
        )

    project_repos = max(1, int(stats["repos"]) - 1)
    live_count = min(project_repos, int(stats["live_deployments"]))
    ratio = live_count / project_repos
    ring_r = 38
    ring_c = 2 * 3.1415926 * ring_r
    dash_on = round(ring_c * ratio, 1)
    dash_off = round(ring_c - dash_on, 1)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="496" height="206" viewBox="0 0 496 206" role="img" aria-label="GitHub Stats for {safe_user}">
  <style>
    .h {{ font: 700 16px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_primary}; }}
    .sub {{ font: 500 11px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; }}
    .k {{ font: 500 13px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_secondary}; }}
    .v {{ font: 600 13.5px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_primary}; }}
    .ringVal {{ font: 700 20px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_primary}; }}
    .ringLbl {{ font: 600 9.5px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; letter-spacing: 0.05em; }}
  </style>
  {_card_frame(496, 206, 16, palette)}
  <text x="24" y="34" class="h">{safe_label} &#183; Telemetry</text>
  <text x="24" y="52" class="sub">@{safe_user} &#183; SYNCED {html.escape(str(stats["synced_date"]).upper())}</text>
  <line x1="24" y1="62" x2="312" y2="62" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" />
  {"".join(rows_svg)}
  <g transform="translate(406, 114)">
    <rect x="-66" y="-58" width="132" height="116" rx="12" fill="{palette.subtle_bg}" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" />
    <circle cx="0" cy="-2" r="{ring_r}" fill="none" stroke="{palette.track}" stroke-width="6.5" />
    <circle cx="0" cy="-2" r="{ring_r}" fill="none" stroke="{palette.status_live}" stroke-width="6.5" stroke-linecap="round" stroke-dasharray="{dash_on} {dash_off}" transform="rotate(-90 0 -2)" />
    <text x="0" y="-4" text-anchor="middle" dominant-baseline="middle" class="ringVal">{live_count}/{project_repos}</text>
    <text x="0" y="14" text-anchor="middle" dominant-baseline="middle" class="ringLbl">LIVE APPS</text>
  </g>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_top_langs_svg(
    langs: list[tuple[str, str, int, float]],
    palette: ThemePalette,
) -> str:
    bar_x = 24.0
    bar_w = 448.0
    bar_parts: list[str] = []
    cur_x = bar_x
    for idx, (name, color, _sz, pct) in enumerate(langs):
        seg_color = DARK_LANG_OVERRIDES.get(name, color) if palette.name == "dark" else color
        seg_w = (pct / 100.0) * bar_w
        if idx == len(langs) - 1:
            seg_w = max(0.0, bar_x + bar_w - cur_x)
        if seg_w > 0.4:
            bar_parts.append(
                f'<rect x="{cur_x:.2f}" y="66" width="{seg_w:.2f}" height="10" fill="{html.escape(seg_color, quote=True)}" />'
            )
            cur_x += seg_w

    legend_parts: list[str] = []
    for idx, (name, color, _sz, pct) in enumerate(langs):
        seg_color = DARK_LANG_OVERRIDES.get(name, color) if palette.name == "dark" else color
        col = idx % 2
        row = idx // 2
        lx = 28 + col * 230
        ly = 104 + row * 24
        safe_name = html.escape(name, quote=True)
        legend_parts.append(
            f'<circle cx="{lx}" cy="{ly - 4}" r="4.5" fill="{html.escape(seg_color, quote=True)}" />'
            f'<text x="{lx + 12}" y="{ly}" class="lang">{safe_name}</text>'
            f'<text x="{lx + 206}" y="{ly}" text-anchor="end" class="pct">{pct:.2f}%</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="496" height="206" viewBox="0 0 496 206" role="img" aria-label="Most Used Languages">
  <defs>
    <clipPath id="barClip-{palette.name}">
      <rect x="24" y="66" width="448" height="10" rx="5" />
    </clipPath>
  </defs>
  <style>
    .h {{ font: 700 16px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_primary}; }}
    .sub {{ font: 500 11px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; }}
    .lang {{ font: 500 12.5px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_secondary}; }}
    .pct {{ font: 500 12px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; }}
  </style>
  {_card_frame(496, 206, 16, palette)}
  <text x="24" y="34" class="h">Byte-Weighted Stack Mix</text>
  <text x="24" y="52" class="sub">OWNED PUBLIC REPOSITORIES (TOP 8)</text>
  <g clip-path="url(#barClip-{palette.name})">
    <rect x="24" y="66" width="448" height="10" fill="{palette.track}" />
    {"".join(bar_parts)}
  </g>
  {"".join(legend_parts)}
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_activity_dashboard_svg(
    stats: dict[str, Any],
    last_30: list[tuple[str, int]],
    palette: ThemePalette,
) -> str:
    """30-day area velocity chart + streak strip (adapted from github-readme-activity-graph, MIT)."""
    width, height = 1004, 214
    plot_x, plot_y, plot_w, plot_h = 28.0, 68.0, 690.0, 108.0
    max_val = max(4, *(c for _, c in last_30))

    pts: list[tuple[float, float, int]] = []
    denom = max(1, len(last_30) - 1)
    for idx, (_date, count) in enumerate(last_30):
        x = plot_x + (idx / denom) * plot_w
        y = plot_y + plot_h - (count / max_val) * plot_h
        pts.append((x, y, count))

    line_d = " ".join(f"{'M' if i == 0 else 'L'} {x:.1f} {y:.1f}" for i, (x, y, _) in enumerate(pts))
    area_d = (
        f"{line_d} L {pts[-1][0]:.1f} {plot_y + plot_h:.1f} L {pts[0][0]:.1f} {plot_y + plot_h:.1f} Z"
        if pts
        else ""
    )

    grid_lines = "".join(
        f'<line x1="{plot_x}" y1="{plot_y + plot_h * r:.1f}" x2="{plot_x + plot_w}" y2="{plot_y + plot_h * r:.1f}" '
        f'stroke="{palette.grid}" stroke-opacity="0.08" stroke-width="1" />'
        for r in (0.0, 0.5, 1.0)
    )
    dots = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="{palette.card_bg}" stroke="{palette.accent}" stroke-width="1.6" />'
        for x, y, c in pts
        if c > 0
    )

    start_lbl = last_30[0][0] if last_30 else ""
    end_lbl = last_30[-1][0] if last_30 else ""

    strip_items = [
        ("CURRENT STREAK", f"{stats['current_streak']}d"),
        ("LONGEST STREAK", f"{stats['longest_streak']}d"),
        ("LAST 30 DAYS", str(stats["last_30_total"])),
        ("PEAK DAY", f"{stats['peak_day']}/d"),
    ]
    strip_svg: list[str] = []
    for idx, (lbl, val) in enumerate(strip_items):
        row_y = 60 + idx * 34
        strip_svg.append(
            f'<text x="760" y="{row_y}" class="sk">{lbl}</text>'
            f'<text x="960" y="{row_y}" text-anchor="end" class="sv">{html.escape(val)}</text>'
            + (
                f'<line x1="760" y1="{row_y + 11}" x2="960" y2="{row_y + 11}" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" />'
                if idx < len(strip_items) - 1
                else ""
            )
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="30-Day Contribution Velocity and Streak Summary">
  <defs>
    <linearGradient id="velArea-{palette.name}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{palette.accent_soft}" stop-opacity="0.28" />
      <stop offset="100%" stop-color="{palette.accent_soft}" stop-opacity="0.0" />
    </linearGradient>
  </defs>
  <style>
    .h {{ font: 700 16px -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; fill: {palette.fg_primary}; }}
    .sub {{ font: 500 11px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; }}
    .axis {{ font: 500 10.5px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; }}
    .sk {{ font: 600 10.5px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_muted}; letter-spacing: 0.05em; }}
    .sv {{ font: 700 14px "SFMono-Regular", Consolas, Menlo, monospace; fill: {palette.fg_primary}; }}
  </style>
  {_card_frame(width, height, 16, palette)}
  <text x="28" y="34" class="h">30-Day Contribution Velocity</text>
  <text x="28" y="51" class="sub">{stats['last_30_total']} CONTRIBUTIONS IN WINDOW &#183; PEAK {stats['peak_day']}/DAY</text>
  {grid_lines}
  <path d="{area_d}" fill="url(#velArea-{palette.name})" />
  <path d="{line_d}" fill="none" stroke="{palette.accent}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
  {dots}
  <text x="{plot_x}" y="196" class="axis">{html.escape(start_lbl)}</text>
  <text x="{plot_x + plot_w}" y="196" text-anchor="end" class="axis">{html.escape(end_lbl)}</text>
  <rect x="742" y="28" width="234" height="162" rx="12" fill="{palette.subtle_bg}" stroke="{palette.border}" stroke-opacity="{palette.border_opacity}" />
  {"".join(strip_svg)}
</svg>
"""
    ET.fromstring(svg)
    return svg


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate dual-theme GitHub profile telemetry SVGs")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", default="")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--from-json", default="", help="Optional local GraphQL JSON file for deterministic testing")
    args = parser.parse_args()

    if args.from_json:
        raw = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        user_data = raw["data"]["user"] if "data" in raw else raw
    else:
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if not token:
            raise SystemExit("GITHUB_TOKEN environment variable is required")
        user_data = fetch_github_stats(args.username, token)

    stats, langs, last_30 = compute_summary(user_data)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    for palette in THEMES:
        (out / f"kpi-ribbon-{palette.name}.svg").write_text(
            render_kpi_ribbon_svg(stats, palette), encoding="utf-8"
        )
        (out / f"github-stats-{palette.name}.svg").write_text(
            render_stats_svg(args.username, stats, palette, display_name=args.display_name),
            encoding="utf-8",
        )
        (out / f"top-langs-{palette.name}.svg").write_text(
            render_top_langs_svg(langs, palette), encoding="utf-8"
        )
        (out / f"activity-dashboard-{palette.name}.svg").write_text(
            render_activity_dashboard_svg(stats, last_30, palette), encoding="utf-8"
        )

    # Backwards-compatible aliases (dark default)
    (out / "github-stats.svg").write_text(
        render_stats_svg(args.username, stats, DARK_PALETTE, display_name=args.display_name),
        encoding="utf-8",
    )
    (out / "top-langs.svg").write_text(
        render_top_langs_svg(langs, DARK_PALETTE),
        encoding="utf-8",
    )
    print(f"Generated 10 telemetry SVGs in {out}")


if __name__ == "__main__":
    main()
