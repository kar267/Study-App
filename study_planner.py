import csv
import json
import math
import re
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass
class Topic:
    subject: str
    title: str
    summary: str
    weakness: int = 3  # 1 (strong) to 5 (weakest)


def extract_text_from_file(file_path: str) -> str:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    suffix = path.suffix.lower()

    if suffix == ".pptx":
        try:
            from pptx import Presentation
        except ImportError as exc:
            raise ImportError("Install python-pptx to read .pptx files: pip install python-pptx") from exc

        prs = Presentation(str(path))
        slides_text: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            parts: list[str] = [f"## Slide {idx}"]
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame:
                    txt = shape.text_frame.text.strip()
                    if txt:
                        parts.append(txt)
                if getattr(shape, "has_table", False) and shape.table:
                    for row in shape.table.rows:
                        cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
                        if cells:
                            parts.append(" | ".join(cells))
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"Speaker Notes: {notes}")
            if len(parts) > 1:
                slides_text.append("\n".join(parts))
        return "\n\n".join(slides_text)

    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ImportError("Install pypdf to read .pdf files: pip install pypdf") from exc

        reader = PdfReader(str(path))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            extracted = (page.extract_text() or "").strip()
            if extracted:
                pages_text.append(f"## Page {idx}\n{extracted}")
        return "\n\n".join(pages_text)

    if suffix == ".csv":
        rows: list[str] = []
        with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                cleaned = [cell.strip() for cell in row if cell.strip()]
                if cleaned:
                    rows.append(" - ".join(cleaned))
        return "\n".join(rows)

    return path.read_text(encoding="utf-8", errors="replace")

def parse_notes_into_topics(raw_text: str, subject: str, weakness: int = 3) -> list[Topic]:
    weakness = max(1, min(5, int(weakness)))
    cleaned_input = raw_text.strip()
    if not cleaned_input:
        return []

    # Use re.MULTILINE flag argument so it works cleanly in Python 3.15+
    blocks = re.split(r"\n\s*\n|^#+\s+", cleaned_input, flags=re.MULTILINE)
    topics: list[Topic] = []

    for block in blocks:
        lines = [ln.strip(" -*\t") for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        title = lines[0][:80]
        summary = " ".join(lines[1:]) if len(lines) > 1 else lines[0]
        if len(summary) > 350:
            summary = summary[:347] + "..."
        topics.append(Topic(subject=subject, title=title, summary=summary, weakness=weakness))

    return topics or [
        Topic(
            subject=subject,
            title=f"{subject} Core Review",
            summary=cleaned_input[:300],
            weakness=weakness,
        )
    ]


def _build_study_block(topic: Topic, minutes: int, day_num: int) -> dict:
    short_summary = topic.summary if len(topic.summary) <= 180 else topic.summary[:177] + "..."
    checklist = [
        f"Active recall: explain '{topic.title}' from memory without looking at notes",
        f"Review key definitions, mechanisms, and exceptions in: {short_summary}",
        f"Create or sketch a quick summary diagram/table for {topic.title}",
        f"Complete self-test questions on {topic.title} and log any gaps",
    ]
    flashcards = [
        {
            "front": f"What are the core concepts of '{topic.title}' ({topic.subject})?",
            "back": short_summary,
        },
        {
            "front": f"Where do students most commonly make mistakes on '{topic.title}'?",
            "back": f"Confusing terms or skipping step-by-step reasoning in {topic.title}. Re-check: {short_summary}",
        },
    ]
    practice_questions = [
        {
            "type": "Short Answer",
            "question": f"Summarize '{topic.title}' in 3–4 sentences and explain why it matters in {topic.subject}.",
            "guide": f"Cover the main mechanism/definition ({short_summary}) and its practical or exam relevance.",
        },
        {
            "type": "Application / Compare",
            "question": f"Given a new exam scenario involving '{topic.title}', how would you test or apply it?",
            "guide": f"State the rule/principle first, trace inputs to outcomes, and verify edge cases.",
        },
    ]
    return {
        "day": day_num,
        "subject": topic.subject,
        "topic": topic.title,
        "weakness": topic.weakness,
        "minutes": minutes,
        "checklist": checklist,
        "flashcards": flashcards,
        "practice_questions": practice_questions,
    }


def generate_plan(
    topics: list[Topic],
    study_days: int = 7,
    rest_every: int = 3,
    hours_per_day: float = 4.0,
) -> list[dict]:
    if not topics:
        raise ValueError("At least one topic is required to generate a study plan.")

    study_days = max(1, int(study_days))
    hours_per_day = max(0.5, float(hours_per_day))
    minutes_per_study_day = int(round(hours_per_day * 60))

    # Determine which days are rest days vs active study days
    active_days: list[int] = []
    rest_days: set[int] = set()
    consecutive_study = 0

    for day in range(1, study_days + 1):
        if rest_every > 0 and consecutive_study >= rest_every and day < study_days:
            rest_days.add(day)
            consecutive_study = 0
        else:
            active_days.append(day)
            consecutive_study += 1

    if not active_days:
        active_days = [1]
        rest_days.discard(1)

    # Weight topics by weakness (higher weakness = more study time)
    ranked_topics = sorted(topics, key=lambda t: (-t.weakness, t.subject, t.title))
    total_weight = sum(max(1, t.weakness) for t in ranked_topics)
    total_available_minutes = minutes_per_study_day * len(active_days)

    allocations: list[tuple[Topic, int]] = []
    for t in ranked_topics:
        weight = max(1, t.weakness)
        allocated = max(15, int(round((weight / total_weight) * total_available_minutes)))
        allocations.append((t, allocated))

    # Build day-by-day schedule
    plan: list[dict] = []
    topic_idx = 0
    remaining_topic_mins = allocations[0][1]

    for day in range(1, study_days + 1):
        if day in rest_days:
            plan.append(
                {
                    "day": day,
                    "type": "Rest & Recovery Day",
                    "allocated_minutes": 0,
                    "blocks": [
                        "Scheduled recovery day: step away from heavy study, get sleep, and do light review only if desired."
                    ],
                }
            )
            continue

        day_mins_left = minutes_per_study_day
        day_blocks: list[dict] = []

        while day_mins_left > 0 and topic_idx < len(allocations):
            current_topic, _ = allocations[topic_idx]
            chunk = min(day_mins_left, remaining_topic_mins)
            if chunk >= 10 or len(day_blocks) == 0:
                day_blocks.append(_build_study_block(current_topic, chunk, day))
                day_mins_left -= chunk
                remaining_topic_mins -= chunk
            else:
                # Absorb tiny remainder into the last block of the day
                day_blocks[-1]["minutes"] += chunk
                day_mins_left -= chunk
                remaining_topic_mins -= chunk

            if remaining_topic_mins <= 0:
                topic_idx += 1
                if topic_idx < len(allocations):
                    remaining_topic_mins = allocations[topic_idx][1]

        # If all topics were finished earlier, add a consolidation review block
        if not day_blocks:
            review_topic = ranked_topics[day % len(ranked_topics)]
            day_blocks.append(_build_study_block(review_topic, minutes_per_study_day, day))

        actual_mins = sum(b["minutes"] for b in day_blocks)
        plan.append(
            {
                "day": day,
                "type": "Active Study Day",
                "allocated_minutes": actual_mins,
                "blocks": day_blocks,
            }
        )

    return plan


def export_markdown(plan: list[dict], output_path: str) -> None:
    lines: list[str] = ["# Exam Revision Plan", ""]
    for entry in plan:
        lines.append(f"## Day {entry['day']} — {entry['type']} ({entry['allocated_minutes']} mins)")
        lines.append("")
        for block in entry["blocks"]:
            if isinstance(block, str):
                lines.append(f"- {block}")
                lines.append("")
                continue
            lines.append(f"### {block['subject']}: {block['topic']} ({block['minutes']} mins)")
            lines.append("**Checklist**")
            for item in block["checklist"]:
                lines.append(f"- [ ] {item}")
            lines.append("")
            lines.append("**Flashcards**")
            for fc in block["flashcards"]:
                lines.append(f"- **Q:** {fc['front']}  \n  **A:** {fc['back']}")
            lines.append("")
            lines.append("**Practice Questions**")
            for pq in block["practice_questions"]:
                lines.append(f"- *[{pq['type']}]* {pq['question']}  \n  *Guide:* {pq['guide']}")
            lines.append("")

    Path(output_path).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sample_genetics = """
# Mendelian & Molecular Genetics
Dominant vs recessive alleles, Punnett squares, test crosses, and linked genes.

Gene Regulation & Transcription
Lac operon, promoters, enhancers, transcription factors, and epigenetic methylation.
"""
    sample_ecology = """
# Population & Community Ecology
Logistic vs exponential growth, carrying capacity (K), density-dependent factors, and trophic cascades.
"""
    all_topics = (
        parse_notes_into_topics(sample_genetics, subject="Genetics", weakness=4)
        + parse_notes_into_topics(sample_ecology, subject="Ecology", weakness=5)
    )
    generated = generate_plan(all_topics, study_days=7, rest_every=3, hours_per_day=4.0)
    Path("study_plan.json").write_text(json.dumps([asdict(t) for t in all_topics], indent=2), encoding="utf-8")
    export_markdown(generated, "study_plan.md")
    print(f"Generated {len(generated)} days -> study_plan.md")