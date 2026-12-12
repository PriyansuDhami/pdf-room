"""Small offline NLP layer: normalization, intent detection and English stemming.

No trained model, network calls, or NLTK corpus downloads are required.
"""
from difflib import get_close_matches
from functools import lru_cache
import re
import unicodedata

from nltk.stem.snowball import EnglishStemmer

STOP = set("a an the and or of to in on for is are was were be been being with by as at from that this it these those what which who how why when where explain describe tell me about please simple simply make create give notes revision main key points ideas concept concepts summarize summarise summary passages pdf study question answer quiz more entered written mentioned listed file document can could would do does did my his her their your he she they i you us we s t know want need show get some thanks thank hi hello hey entered called".split())
TYPO = {"wht": "what", "whats": "what is", "whos": "who is", "nam": "name", "nme": "name", "skils": "skills", "skiils": "skills", "educaton": "education", "quize": "quiz", "summery": "summary", "summarise": "summarize", "plz": "please", "pls": "please", "abt": "about", "u": "you", "r": "are", "projcts": "projects", "expereince": "experience"}
ALIASES = {"qualification": "education", "qualifications": "education", "college": "education", "university": "education", "school": "education", "studied": "education", "abilities": "skills", "ability": "skills", "skill": "skills", "technologies": "skills", "competencies": "skills", "employment": "experience", "jobs": "experience", "job": "experience", "mail": "email", "telephone": "phone", "mobile": "phone", "contact": "contact", "certificates": "certifications", "certificate": "certifications"}
KNOWN = STOP | set(TYPO) | set(ALIASES) | set(ALIASES.values()) | set("name whose author owner prepared submitted resume cv email phone number contact roll registration projects experience education skills certifications test practice summary summarize overview document file pdf information details belongs work learned learning myself yourself introduce introduction profile background shorter short formal casual interview professional seconds pitch intro".split())
_STEMMER = EnglishStemmer()


def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def surface_terms(text):
    return [word for word in words(text) if word not in STOP and len(word) > 1]


@lru_cache(maxsize=20000)
def stem(word):
    return _STEMMER.stem(ALIASES.get(word, word))


def search_terms(text):
    return [stem(word) for word in surface_terms(text)]


def normalize_question(text, vocabulary=()):
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    vocabulary = set(vocabulary)
    corrections = []

    def replace(match):
        original = match[0]
        word = original.casefold()
        replacement = TYPO.get(word)
        if replacement is None and len(word) >= 5 and word not in KNOWN and word not in vocabulary:
            possible = get_close_matches(word, vocabulary, n=2, cutoff=.86)
            # A single close document word is a conservative spelling suggestion.
            if len(possible) == 1:
                replacement = possible[0]
        if replacement and replacement != word:
            corrections.append((original, replacement))
            return replacement
        return original

    return re.sub(r"[^\W_]+", replace, text), list(dict.fromkeys(corrections))


def name_requested(text):
    text = text.casefold()
    if re.search(r"\b(project|company|college|university|course|process|algorithm)\s+name\b|\bname\s+of\s+(?:the\s+)?(project|company|college|university|course|process|algorithm)\b", text):
        return False
    return bool(re.search(
        r"^\s*(?:the\s+)?names?\s*[?!.]*\s*$|\bwhose\b.*\b(pdf|document|file|resume|résumé|cv)\b|"
        r"\b(my|his|her|their|student'?s?|candidate'?s?|person'?s?|full)\s+name\b|"
        r"\bname\b.*\b(entered|written|mentioned|listed|pdf|document|file|resume)\b|"
        r"\bwho\b.*\b(wrote|author|submitted|prepared|belongs|person|owns)\b|"
        r"^\s*who\s+is\s+(he|she|this|that)\s*[?!.]*\s*$|"
        r"\b(author|submitted by|prepared by)\b.*\b(who|name)\b", text))


def intent(text):
    lower = text.casefold().strip(" ?!.")
    if re.search(r"\bwhere\b.*\b(from|live|lives|based)\b|\b(hometown|birthplace|native place)\b", lower):
        return "location"
    if re.search(r"\b(introduce|introduction|intro|elevator pitch)\b", lower):
        return "introduction"
    if re.search(r"\b(?:tell|explain|describe|details?|information|info|about)\b.*\b(myself|yourself|him|her|them|this person|this candidate)\b|\b(about me|summari[sz]e my (profile|resume|résumé)|my background|my profile|describe myself|who am i)\b", lower):
        return "profile"
    if lower in {"hi", "hello", "hey", "thanks", "thank you"}:
        return "greeting"
    if lower in {"help", "how do i use this", "what can i ask", "what can you do", "how to use this app"}:
        return "help"
    if name_requested(text):
        return "name"
    if re.search(r"\b(e-?mail|mail address)\b", lower):
        return "email"
    if re.search(r"\b(phone|mobile|telephone|contact number)\b", lower):
        return "phone"
    if re.search(r"\b(what can (he|she|they) do|what (is|are) (he|she|they) good at)\b", lower):
        return "skills"
    if re.search(r"\bwhere\b.*\b(study|studied|learn|learned)\b", lower):
        return "education"
    tokens = set(search_terms(text))
    for category in ("skills", "education", "projects", "experience", "certifications"):
        if stem(category) in tokens:
            return category
    if re.search(r"\b(summarize|summary|overview|what is (this|the) (pdf|file|document) about|what does (this|the) (pdf|file|document) (say|contain))\b", lower):
        return "summary"
    return "search"


def requested_mode(text, selected):
    if selected != "Ask a question":
        return selected
    lower = text.casefold()
    if re.search(r"\b(quiz|test me|practice questions)\b", lower):
        return "Quiz me"
    if re.search(r"\b(notes|summarize|summary|overview|key points|key ideas)\b", lower):
        return "Study notes"
    return selected


def resolve_followup(question, previous):
    if intent(previous) in {"profile", "introduction"} and re.search(r"\b(shorter|short|formal|casual|professional|simpler|seconds|longer)\b", question.casefold()) and intent(question) == "search":
        return previous + " " + question
    # Explicit entity questions stand on their own, even if they say 'this file'.
    if intent(question) != "search":
        return question
    if re.search(r"\b(this|that|it|these|those|more|same)\b", question.casefold()):
        return previous + " " + question
    return question
