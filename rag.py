"""Small, session-local RAG pipeline. No database or framework required."""
from dataclasses import dataclass
from io import BytesIO
import math
from collections import Counter
import re

from pypdf import PdfReader
from nlp import search_terms, surface_terms, name_requested, intent

MAX_CHUNKS = 600


@dataclass(frozen=True)
class Chunk:
    source: str
    page: int
    text: str


def split_text(text: str, size: int = 1800, overlap: int = 250) -> list[str]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Overlap must be smaller than a positive chunk size.")
    # Keep field boundaries: names on forms often occupy their own line.
    text = re.sub(r"[^\S\n]+", " ", text.replace("\r\n", "\n")).strip()
    parts = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        parts.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return parts


def extract_pdf(name: str, data: bytes) -> tuple[list[Chunk], int]:
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("Each PDF must be 10 MB or smaller.")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are not supported. Upload an unlocked copy.")
        if len(reader.pages) > 200:
            raise ValueError("Each PDF must contain at most 200 pages.")
        chunks, empty_pages = [], 0
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            parts = split_text(text)
            empty_pages += not bool(parts)
            chunks.extend(Chunk(name, number, part) for part in parts)
            if len(chunks) > MAX_CHUNKS:
                raise ValueError("PDF is too large to index. Upload a smaller chapter.")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read {name}. Upload a valid, text-based PDF.") from exc
    if not chunks:
        raise ValueError(f"No readable text in {name}. Please use a PDF with selectable text instead of scanned images.")
    return chunks, empty_pages


MODES = {name: name for name in ("Ask a question", "Study notes", "Quiz me")}


def terms(text):
    return search_terms(text)


def is_name_question(question):
    return name_requested(question)


def name_fields(text):
    """Read explicitly labelled names, without guessing ownership from filenames."""
    label = r"(?:student(?:['’]s)?\s+name|candidate(?:['’]s)?\s+name|full\s+name|name\s+of\s+(?:the\s+)?student|name|submitted\s+by|prepared\s+by|author(?:ed\s+by)?)"
    next_field = r"(?:roll\s*(?:no\.?|number)|registration|enrolment|enrollment|student\s*id|email|e-mail|phone|mobile|class|course|branch|department|semester|section|date|address|father|mother|guardian|signature|subject|college|university|age|gender)"
    pattern = re.compile(
        r"(?<!\w)(?P<label>" + label + r")\s*[:：\-–]?\s*(?P<value>[^\n:：]{2,100}?)(?=\n|\s+" + next_field + r"\b|$)", re.I)
    result = []
    for match in pattern.finditer(text):
        prefix = text[max(0, match.start() - 25):match.start()]
        if re.search(r"(?:father|mother|guardian|teacher|professor)(?:['’]s)?\s*$", prefix, re.I):
            continue
        value = match["value"].strip(" \t.,;:-–")
        words = value.split()
        if not words or len(words) > 7 or not all(re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[.'’\-])*", word, re.UNICODE) for word in words):
            continue
        if value.lower() in {"of student", "of the student", "not provided", "unknown"}:
            continue
        result.append((match["label"], value))
    return result


def resume_header_name(text):
    """Recognize a name at a résumé's start, backed by contact and section cues."""
    if not re.search(r"\b(education|experience|projects|skills|employment)\b", text, re.I):
        return None
    header = text[:350]
    contact = re.search(r"\+?\d[\d\s().-]{6,}\d|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", header)
    if not contact:
        return None
    lines = [line.strip(" \t|•,–-") for line in header[:contact.start()].splitlines() if line.strip()]
    if lines and lines[0].casefold() in {"resume", "résumé", "curriculum vitae", "cv"}:
        lines.pop(0)
    if not lines:
        return None
    candidate = lines[0]
    words = candidate.split()
    if not 2 <= len(words) <= 5:
        return None
    if not all(re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[.'’\-])*", word) for word in words):
        return None
    if not all(word[0].isupper() or word.casefold() in {"de", "da", "van", "von", "del"} for word in words):
        return None
    if set(word.casefold() for word in words) & {"university", "college", "school", "department", "education", "resume", "curriculum", "vitae", "engineer", "engineering", "science", "technologies", "company", "limited", "contact", "registration", "technical", "skills", "projects", "experience"}:
        return None
    return candidate


def document_names(chunk):
    fields = name_fields(chunk.text)
    # Header detection is confined to the first PDF page; explicit fields work anywhere.
    if not fields and chunk.page == 1:
        name = resume_header_name(chunk.text)
        if name:
            fields.append(("Résumé header", name))
    return fields


def retrieve(question, chunks, top_k=6, pages=None):
    candidates = [c for c in chunks if pages is None or pages[0] <= c.page <= pages[1]]
    if not candidates:
        return []
    if is_name_question(question):
        labelled = [(c, 1.0) for c in candidates if document_names(c)]
        # Return context even when no name exists, so the tutor explains that limit.
        return labelled[:top_k] or [(c, 0.0) for c in candidates[:top_k]]
    category = intent(question)
    if category in {"profile", "introduction", "location"}:
        # Keep one person's résumé together; don't blend several uploaded people.
        resumes = [c for c in candidates if document_names(c)]
        files = {c.source for c in resumes}
        if len(files) > 1:
            return [(c, 1.0) for c in resumes[:top_k]]
        selected = [c for c in candidates if not files or c.source in files]
        anchors = [c for c in selected if document_names(c)]
        relevant = [c for c in selected if re.search(r"\b(education|skills|projects|experience|qualifications)\b", c.text, re.I)]
        ordered = list(dict.fromkeys(anchors + relevant + selected))
        return [(c, 1.0) for c in ordered[:top_k]]
    if category in {"email", "phone"}:
        marker = r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}" if category == "email" else r"\+?\d[\d ().-]{7,}\d"
        return [(c, 1.0) for c in candidates if re.search(marker, c.text)][:top_k]
    query = set(terms(question))
    if category in SECTIONS:
        query = set(terms(" ".join(SECTIONS[category])))
    elif category in {"summary", "greeting", "help"}:
        query = set()
    # Generic study requests intentionally sample the selected range.
    if not query:
        if len(candidates) <= top_k:
            return [(c, 1.0) for c in candidates]
        positions = [round(i * (len(candidates) - 1) / (top_k - 1)) for i in range(top_k)] if top_k > 1 else [0]
        return [(candidates[i], 1.0) for i in positions]
    documents = [Counter(terms(c.text)) for c in candidates]
    average = sum(sum(d.values()) for d in documents) / len(documents) or 1
    frequency = {word: sum(word in d for d in documents) for word in query}
    ranked = []
    for chunk, document in zip(candidates, documents):
        length = sum(document.values())
        score = 0.0
        for word in query:
            count = document[word]
            idf = math.log(1 + (len(documents) - frequency[word] + .5) / (frequency[word] + .5))
            score += idf * count * 2.5 / (count + 1.5 * (.25 + .75 * length / average))
        if score > 0:
            ranked.append((chunk, score))
    return sorted(ranked, key=lambda item: -item[1])[:top_k]


def study_sentences(question, matches):
    query, seen, result = set(terms(question)), set(), []
    for number, (chunk, _) in enumerate(matches, 1):
        sentences = re.split(r"(?<=[.!?।])\s+|\n+", chunk.text)
        ranked = sorted(enumerate(sentences), key=lambda item: -len(query.intersection(terms(item[1]))))
        for _, sentence in ranked:
            sentence = sentence.strip()
            if len(sentence) < 3 or sentence.casefold() in seen:
                continue
            seen.add(sentence.casefold())
            # Keep complete sentences; don't turn truncated statements into facts.
            result.append((sentence, number))
            if sum(n == number for _, n in result) >= 2:
                break
    return result[:8]


SECTIONS = {
    "skills": ("Technical Skills", "Skills", "Core Competencies"),
    "education": ("Education", "Academic Qualifications", "Qualifications"),
    "projects": ("Projects", "Personal Projects", "Academic Projects"),
    "experience": ("Work Experience", "Experience", "Employment"),
    "certifications": ("Certifications", "Certificates"),
}
SECTION_BOUNDARY = "|".join(re.escape(s) for values in SECTIONS.values() for s in values) + r"|Achievements|Interests|References|Competitive Programming"


def section_passages(category, matches):
    result = []
    labels = "|".join(re.escape(s) for s in sorted(SECTIONS[category], key=len, reverse=True))
    for number, (chunk, _) in enumerate(matches, 1):
        for match in re.finditer(r"\b(?:" + labels + r")\b\s*:?", chunk.text, re.I):
            rest = chunk.text[match.end():]
            boundary = re.search(r"\b(?:" + SECTION_BOUNDARY + r")\b", rest, re.I)
            text = rest[:boundary.start()] if boundary else rest
            text = text.strip(" \n:|–-")
            if text:
                result.append(f"{text} [S{number}]")
    return list(dict.fromkeys(result))[:4]


def personal_response(question, matches):
    people = []
    for number, (chunk, _) in enumerate(matches, 1):
        for label, name in document_names(chunk):
            if label.casefold().startswith("author"):
                continue
            if (chunk.source, name.casefold()) not in [(file, person.casefold()) for file, person, _ in people]:
                people.append((chunk.source, name, number))
    if len({(file, name.casefold()) for file, name, _ in people}) > 1:
        return "I found more than one person in these documents. Upload just the résumé you want to use so I can keep the introduction accurate."
    education = section_passages("education", matches)
    skills = section_passages("skills", matches)
    name = people[0][1] if people else None
    name_source = people[0][2] if people else None
    facts = []
    if education:
        education_text = education[0]
        source = re.search(r"\[S\d+\]", education_text)[0]
        institution = re.search(r"(?:[A-Z][A-Za-z&.'’\-]*\s+){0,6}(?:University|College|Institute)(?=\b|[A-Z])", education_text)
        degree = re.search(r"\b(?:B\.?\s?Tech|M\.?\s?Tech|B\.?Sc|M\.?Sc|BCA|MCA|MBA|BBA|Bachelor(?:'s)?|Master(?:'s)?)(?:\s+(?:in|of)\s+[A-Za-z &]{3,65}?(?=\s*[—–|\n]|\s+CGPA|\s+\d{4}|\s*\[S|$))?", education_text, re.I)
        if institution or degree:
            description = (degree[0].strip() if degree else "") + (" at " if degree and institution else "") + (institution[0].strip() if institution else "")
            facts.append(("education", description, source))
    technologies = ("JavaScript", "TypeScript", "Python", "Java", "C++", "C#", "SQL", "HTML", "CSS", "FastAPI", "Flask", "React", "Docker", "Git", "MySQL", "PostgreSQL", "Machine Learning", "Data Analysis", "Excel", "Power BI")
    if skills:
        text = skills[0]
        listed = [technology for technology in technologies if re.search(r"(?<!\w)" + re.escape(technology) + r"(?!\w)", text, re.I)]
        if listed:
            facts.append(("skills", ", ".join(listed[:6]), re.search(r"\[S\d+\]", text)[0]))
    if not name and not facts:
        return "I need a readable résumé to write a personal introduction. Upload your résumé and include the pages with your name, education, and skills."
    introduction = intent(question) == "introduction"
    short = bool(re.search(r"\b(shorter|short|brief|30\s*second)\b", question, re.I))
    if not introduction:
        lines = [f"Here’s a quick overview of the résumé" + (f" for {name} [S{name_source}]" if name else "") + ":"]
        for kind, value, source in facts:
            lines.append(f"• {kind.capitalize()}: {value} {source}")
        if not short:
            projects = section_passages("projects", matches)
            if projects:
                text = projects[0]
                first = re.split(r"(?<=[.!?])\s+|\n+|[•]", re.sub(r"\s*\[S\d+\]", "", text))[0].strip()
                if first:
                    lines.append(f"• Projects: {first[:240]}{'…' if len(first) > 240 else ''} {re.search(r'\[S\d+\]', text)[0]}")
        return "\n\n".join(lines)
    formal = bool(re.search(r"\b(formal|professional|interview)\b", question, re.I))
    third_person = bool(re.search(r"\b(him|her|them|his|their)\b", question, re.I))
    lines = [(f"{name} [S{name_source}]." if third_person else ("Hello, my name is " if formal else "Hi, I’m ") + f"{name} [S{name_source}].")] if name else []
    for kind, value, source in facts[:1 if short else 2]:
        possessive = "Their" if third_person else "My"
        lines.append((f"{possessive} educational background includes {value} {source}." if kind == "education" else f"{possessive} skills include {value} {source}."))
    return "Here’s a draft you can adapt:\n\n" + " ".join(lines)


def answer(question, mode, matches):
    category = intent(question)
    if category == "location":
        locations = []
        for number, (chunk, _) in enumerate(matches, 1):
            for match in re.finditer(r"(?:hometown|birthplace|native place|based in|home city)\s*[:：\-]?\s*([^\n|.;]{2,80})(?=\n|\||[.;]|$)", chunk.text, re.I):
                locations.append(f"{match[1].strip()} [S{number}]")
        if locations:
            return "The document states: " + "; ".join(dict.fromkeys(locations)) + "."
        return "The résumé doesn’t state a hometown in these pages. School or university locations don’t establish where someone is from. I can tell you where they studied instead."
    if category in {"profile", "introduction"}:
        return personal_response(question, matches)
    if category in {"greeting", "help"}:
        return "Ask about a topic in your PDF, or try ‘summarize this’, ‘make notes’, or ‘quiz me’. For a résumé, try ‘whose name is in the file?’ or ‘what are their skills?’. You can ask several questions on separate lines."
    if is_name_question(question) and mode == "Ask a question":
        found, seen = [], set()
        for number, (chunk, _) in enumerate(matches, 1):
            for label, value in document_names(chunk):
                identity = (chunk.source, value.casefold())
                if identity not in seen:
                    seen.add(identity)
                    found.append((label, value, number, chunk.source))
        if found:
            if len(found) == 1:
                label, value, number, _ = found[0]
                if label == "Résumé header":
                    return f"This résumé is for {value} [S{number}]."
                if label.casefold().startswith("author"):
                    return f"The author is {value} [S{number}]."
                if label.casefold() in {"submitted by", "prepared by"}:
                    return f"This document was {label.casefold()} {value} [S{number}]."
                return f"The name in this PDF is {value} [S{number}]."
            return "I found these names in your PDFs:\n\n" + "\n".join(
                f"• {value} — {source} [S{number}]" for _, value, number, source in found)
        return "I couldn’t find a person’s name on these pages. Try including the cover page, and check that you can select the name as text in your PDF."
    if not matches:
        return "I couldn’t find a matching passage in the selected pages. Try a term used in your PDF, or widen the page range."
    if mode == "Ask a question" and category in {"email", "phone"}:
        pattern = r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}" if category == "email" else r"(?<!\d)\+?\d[\d ().-]{7,}\d(?!\d)"
        found = []
        for number, (chunk, _) in enumerate(matches, 1):
            for value in re.findall(pattern, chunk.text):
                if category == "phone" and not 10 <= len(re.sub(r"\D", "", value)) <= 15:
                    continue
                found.append(f"{value.strip()} [S{number}]")
        label = "email address" if category == "email" else "phone number"
        if len(found) == 1:
            return f"The {label} is {found[0]}."
        return (f"I found these {label} entries:\n\n" + "\n".join(dict.fromkeys(found))) if found else f"I couldn’t find a {label} in the selected pages."
    if mode == "Ask a question" and category in SECTIONS:
        passages = section_passages(category, matches)
        if passages:
            return category.capitalize() + " from the PDF:\n\n" + "\n\n".join(passages)
    sentences = study_sentences(question, matches)
    if not sentences:
        return "I found matching passages, but not enough complete text for study notes. Open the sources below to read them."
    if mode == "Quiz me":
        cards = []
        used = set()
        for sentence, source in sentences:
            words = sorted(set(surface_terms(sentence)), key=lambda word: (-len(word), word))
            keyword = next((word for word in words if word not in used and len(word) >= 4), None)
            if not keyword:
                continue
            used.add(keyword)
            blank = re.sub(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", "______", sentence, flags=re.I)
            cards.append((blank, keyword, source))
        if not cards:
            return "There isn’t enough text to make fill-in-the-blank practice. Try another topic."
        cards = cards[:5]
        return "Practice quiz · fill in the blanks\n\n" + "\n\n".join(f"{i}. {blank} [S{source}]" for i, (blank, _, source) in enumerate(cards, 1)) + "\n\nAnswer key\n" + "\n".join(f"{i}. {word} [S{source}]" for i, (_, word, source) in enumerate(cards, 1))
    title = {"Ask a question": "Here’s what your PDF says", "Study notes": "Notes & key points"}[mode]
    intro = "These are selected sentences from your reading.\n\n"
    return title + "\n\n" + intro + "\n\n".join(f"{i}. {sentence} [S{source}]" for i, (sentence, source) in enumerate(sentences[:6], 1))
