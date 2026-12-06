"""Merge official NFL weekly reports and Sunday inactives for published games."""
import csv
import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/availability.json"
TEAMS = dict(zip(
    "CARDINALS FALCONS RAVENS BILLS PANTHERS BEARS BENGALS BROWNS COWBOYS BRONCOS LIONS PACKERS TEXANS COLTS JAGUARS CHIEFS RAMS CHARGERS RAIDERS DOLPHINS VIKINGS PATRIOTS SAINTS GIANTS JETS EAGLES STEELERS SEAHAWKS 49ERS BUCCANEERS TITANS COMMANDERS".split(),
    "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LA LAC LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(), strict=True))


def parse(html, inactive):
    page = BeautifulSoup(html, "html.parser")
    reports = {}
    for heading in page.find_all("h3"):
        team = TEAMS.get(heading.get_text(strip=True).upper())
        if not team:
            continue
        block = heading.find_next(["ul", "h3", "h2"])
        if not block or block.name != "ul":
            continue
        groups = {}
        for li in block.find_all("li"):
            line = " ".join(li.get_text().split())
            if inactive:
                if not re.match(r"^[A-Z]{1,6} ", line):
                    continue
                status = "Emergency QB" if "emergency" in line.lower() else "Inactive"
                groups.setdefault(status, []).append(line)
            else:
                status, _, names = line.partition(":")
                if status in {"OUT", "DOUBTFUL", "QUESTIONABLE"}:
                    groups[status.title()] = re.split(r",\s+(?=[A-Z]{1,6} )", names.strip())
        if groups and (not inactive or sum(map(len, groups.values())) >= 2):
            reports[team] = groups
    return reports


def refresh():
    now = datetime.now(timezone.utc)
    data = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    weeks = {}
    with (ROOT / "data/public_results/nfl_2026_graded_games.csv").open() as f:
        for row in csv.DictReader(f):
            if row["model"] != "injury" or not row["kickoff_utc"]:
                continue
            kickoff = datetime.fromisoformat(row["kickoff_utc"])
            if now - timedelta(hours=12) <= kickoff <= now + timedelta(days=6):
                weeks.setdefault((row["season"], row["week"]), []).append(row)
    for (year, week), games in weeks.items():
        urls = [f"https://www.nfl.com/news/nfl-week-{week}-injury-report-{year}-season"]
        if any(g["day"] == "Sunday" and datetime.fromisoformat(g["kickoff_utc"]) <= now + timedelta(minutes=100) for g in games):
            urls.append(f"https://www.nfl.com/news/nfl-week-{week}-inactives-players-ruled-out-sunday-{year}-season")
        for index, url in enumerate(urls):
            response = requests.get(url, timeout=25)
            if response.status_code == 404:
                continue
            response.raise_for_status()
            reports = parse(response.text, bool(index))
            if not reports:
                raise ValueError(f"Missing official team lists at {url}")
            for game in games:
                if index and game["day"] != "Sunday":
                    continue
                for team in (game["away_team"], game["home_team"]):
                    if team not in reports:
                        continue
                    team_data = data.setdefault(game["game_id"], {}).setdefault(team, {})
                    key = "gameday" if index else "report"
                    if key == "report" and "gameday" in team_data:
                        continue
                    if team_data.get(key, {}).get("groups") != reports[team]:
                        team_data[key] = dict(groups=reports[team], source=url, checked=now.isoformat(timespec="seconds"))
    OUTPUT.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    refresh()
