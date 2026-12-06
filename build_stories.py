"""Build the home page with the two scheduled rubrics for one Moscow date."""
from argparse import ArgumentParser
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
from time import time_ns
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
MOSCOW = timezone(timedelta(hours=3))
SCHEDULED_HOUR = 22
PUBLIC_STORIES = "https://sopov-tolead.ru/stories.html"
RUBRICS = {
    "sopov_lider": (r"как не (?:нужно|надо) управлять", "Как не нужно управлять", "Из практики управления"),
    "sopov_praktika": (r"с мир[ау] по нитке", "С миру по нитке…", "Из практики продаж"),
}


def story_day(requested_day, event, now):
    if requested_day:
        return date.fromisoformat(requested_day)
    moscow_now = now.astimezone(MOSCOW)
    if event == "schedule" and moscow_now.hour < SCHEDULED_HOUR:
        return moscow_now.date() - timedelta(days=1)
    return moscow_now.date()


def published_story_day(html):
    page = BeautifulSoup(html, "html.parser")
    days = set()
    for channel in RUBRICS:
        stamps = page.select(f'.story-edition article[data-channel="{channel}"] .rubric time[datetime]')
        if len(stamps) != 1:
            raise RuntimeError(f"Cannot verify the public date for {channel}; keep the deployed page")
        days.add(date.fromisoformat(stamps[0]["datetime"]))
    if len(days) != 1:
        raise RuntimeError("The published stories have different dates; keep the deployed page")
    return days.pop()


def read_published_story_day():
    request = Request(
        f"{PUBLIC_STORIES}?check={time_ns()}",
        headers={"User-Agent": "sopov-site-publication-check/1.0", "Cache-Control": "no-cache"},
    )
    with urlopen(request, timeout=15) as response:
        return published_story_day(response.read())


def read_story(channel, pattern, day):
    request = Request(f"https://t.me/s/{channel}", headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=20) as response:
        feed = BeautifulSoup(response.read(), "html.parser")

    candidates = []
    for post in feed.select(".tgme_widget_message[data-post]"):
        post_id = re.fullmatch(rf"{re.escape(channel)}/(\d+)", post["data-post"])
        message = post.select_one(".tgme_widget_message_text")
        timestamp = post.select_one(".tgme_widget_message_date time[datetime]")
        if not post_id or not message or not timestamp:
            continue
        published = datetime.fromisoformat(timestamp["datetime"]).astimezone(MOSCOW)
        if published.date() != day:
            continue

        for link in message.find_all("a"):
            if re.match(r"^(источник|отзыв сотрудника|рассказ станислава кима)(?:\s|$)", link.get_text(strip=True), re.I):
                link.decompose()
        for br in message.find_all("br"):
            br.replace_with("\n")
        lines = [re.sub(r"\s+", " ", part).strip() for part in message.get_text().splitlines()]
        lines = [part for part in lines if part]
        if len(lines) > 1 and re.fullmatch(rf"[^\w]*{pattern}[.!…\s]*", lines[0], re.I):
            candidates.append((published, int(post_id[1]), lines[1:]))
    if not candidates:
        raise RuntimeError(f"No {channel} story for {day.isoformat()}; keep the last deployed page")
    _, post_id, lines = min(candidates, key=lambda item: (item[0], item[1]))
    return post_id, lines


def replace_story(document, day, channel, pattern, rubric, fallback_title):
    post_id, lines = read_story(channel, pattern, day)
    story = document.select_one(f'article[data-channel="{channel}"]')
    title = fallback_title
    if len(lines) > 1 and len(lines[0]) <= 100:
        title, *lines = lines

    story.clear()
    label = document.new_tag("p", attrs={"class": "rubric"})
    label.string = rubric
    label.append(" · ")
    stamp = document.new_tag("time", datetime=day.isoformat())
    stamp.string = day.strftime("%d.%m.%Y")
    label.append(stamp)
    story.append(label)
    heading = document.new_tag("h3")
    heading.string = title
    story.append(heading)
    for line in lines:
        paragraph = document.new_tag("p")
        paragraph.string = line
        story.append(paragraph)
    link = document.new_tag("a", href=f"https://t.me/{channel}/{post_id}", attrs={"class": "text-link"})
    link.string = "Открыть исходный выпуск ↗"
    story.append(link)
    print(f"{day.isoformat()} {channel}: selected post {post_id}")


def build_sections(homepage):
    templates = BeautifulSoup((ROOT / "sections.html").read_text(encoding="utf-8"), "html.parser")
    pages = {}
    for template in templates.select("template[data-page]"):
        name = template["data-page"]
        filename = f"{name}.html"
        title = f'{template["data-title"]} — Юрий Сопов'
        description = template["data-description"]
        canonical = f"https://sopov-tolead.ru/{filename}"

        page = deepcopy(homepage)
        page.title.string = title
        page.select_one('meta[name="description"]')["content"] = description
        page.select_one('meta[property="og:title"]')["content"] = title
        page.select_one('meta[property="og:description"]')["content"] = description
        page.select_one('meta[property="og:url"]')["content"] = canonical
        page.select_one('link[rel="canonical"]')["href"] = canonical
        nav_href = f'{template.get("data-nav", name)}.html'
        nav_link = page.select_one(f'nav a[href="{nav_href}"]')
        nav_link["aria-current"] = "page" if nav_href == filename else "location"
        page.main.replace_with(deepcopy(template.main))

        if name == "stories":
            edition = page.select_one(".story-edition")
            for story in homepage.select("article[data-channel]"):
                entry = deepcopy(story)
                entry.h3.name = "h2"
                edition.append(entry)
        if name == "book":
            page.select_one('meta[property="og:image"]')["content"] = page.select_one(".cover")["src"]
        pages[filename] = page
    return pages


def build(output, day):
    page = BeautifulSoup((ROOT / "homepage.html").read_text(encoding="utf-8"), "html.parser")
    if day != date(2026, 11, 23):
        for channel, rubric in RUBRICS.items():
            replace_story(page, day, channel, *rubric)

    pages = {"index.html": page, **build_sections(page)}
    output.mkdir(parents=True, exist_ok=True)
    for filename, document in pages.items():
        (output / filename).write_text(str(document), encoding="utf-8")


def main(argv=None, *, now=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("requested_day", nargs="?", default="")
    parser.add_argument("--event", choices=("schedule", "workflow_dispatch"), default="workflow_dispatch")
    parser.add_argument("--github-output", type=Path, help="Guard the public edition and report whether to publish.")
    args = parser.parse_args(argv)
    day = story_day(args.requested_day, args.event, now or datetime.now(MOSCOW))
    should_publish = True
    if args.github_output is not None:
        current_day = read_published_story_day()
        if day < current_day:
            print(f"Skip {day}: the public page already has {current_day}")
            should_publish = False

    if should_publish:
        build(args.output, day)

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as result:
            result.write("publish=true\n" if should_publish else "publish=false\n")


if __name__ == "__main__":
    main()
