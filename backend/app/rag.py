"""Zero-external-API hybrid retriever for local Indian transit advisories.

The retriever blends:
- Lexical TF-IDF cosine similarity over the local JSON knowledge base
- Lightweight semantic concept matching using a synonym/concept lexicon
- Metadata boosts for city, time of day (night window), and anomaly type

No external API, network call, embedding service, or third-party dependency is
required. Everything is deterministic and loads from
``backend/data/transit_advisories.json``.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "transit_advisories.json"

TOKEN_RE = re.compile(r"[a-z0-9\u0900-\u097F]+", re.UNICODE)

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how", "i",
    "in", "is", "it", "my", "of", "on", "or", "should", "the", "to", "was",
    "what", "when", "where", "which", "who", "why", "will", "with", "you",
    "your", "do", "did", "does", "can", "could", "me", "we", "this", "that",
    "if", "about", "after", "before", "have", "has", "had", "not", "no", "am",
    "get", "got", "there", "their", "them", "he", "she", "his", "her", "its",
}

# Conceptual lexicon used for lightweight semantic scoring.
CONCEPT_TERMS: dict[str, tuple[str, ...]] = {
    "meter_tampering": (
        "meter", "tamper", "tampering", "tampered", "fast", "rigged", "seal",
        "calibration", "calibrated", "fixed fare", "extra fare", "overcharge",
        "overcharged", "cheat", "scam", "fraud", "fake receipt", "not working",
    ),
    "airport": (
        "airport", "blr", "kia", "kempegowda", "terminal", "prepaid", "taxi counter",
        "auto counter", "toll", "entry fee", "exit fee", "vayu vajra",
    ),
    "night": (
        "night", "late night", "midnight", "10pm", "10 pm", "22:00", "5am", "5 am",
        "night surcharge", "night charge", "evening", "dark",
    ),
    "fare": (
        "fare", "rate", "tariff", "price", "cost", "charge", "charges", "rupee",
        "rupees", "rs", "km", "kilometer", "kilometre", "meter", "rate card",
        "minimum", "surcharge", "breakup",
    ),
    "detour": (
        "detour", "route", "off-route", "offroute", "deviation", "deviated", "longer",
        "long route", "padding", "diversion", "wrong turn", "reversal", "u-turn",
        "stop", "stopped", "long stop", "delay", "circling",
    ),
    "helpline": (
        "helpline", "emergency", "112", "100", "181", "1091", "108", "1930",
        "police", "sos", "help", "complaint", "grievance", "cyber", "ambulance",
        "women",
    ),
    "auto": (
        "auto", "auto-rickshaw", "autorickshaw", "rickshaw", "three wheeler",
        "three-wheeler",
    ),
    "cab": (
        "cab", "taxi", "ola", "uber", "rapido", "namma yatri", "ride", "car",
        "aggregator", "app",
    ),
    "metro": (
        "metro", "namma metro", "delhi metro", "train", "local train", "bus",
        "vayu vajra", "transit", "station", "platform", "last mile",
    ),
    "safety": (
        "safe", "unsafe", "safety", "share", "live share", "trusted contact",
        "driver", "verify", "registration", "otp", "women", "trust", "pressure",
        "threat", "harassment",
    ),
}

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "bengaluru",
    "bangalore": "bengaluru",
    "blr": "bengaluru",
    "karnataka": "karnataka",
    "mysuru": "mysuru",
    "mysore": "mysuru",
    "mangaluru": "mangaluru",
    "mangalore": "mangaluru",
    "mumbai": "mumbai",
    "bombay": "mumbai",
    "maharashtra": "maharashtra",
    "delhi": "delhi",
    "new delhi": "delhi",
    "ncr": "delhi",
    "gurugram": "delhi",
    "gurgaon": "delhi",
    "noida": "delhi",
    "chennai": "chennai",
    "madras": "chennai",
    "hyderabad": "hyderabad",
    "kolkata": "kolkata",
    "calcutta": "kolkata",
    "pune": "pune",
    "india": "india",
}

ANOMALY_ALIASES: dict[str, str] = {
    "off_route": "off_route",
    "offroute": "off_route",
    "off-route": "off_route",
    "route_deviation": "off_route",
    "deviation": "off_route",
    "detour": "detour",
    "long_route": "detour",
    "route_padding": "detour",
    "long_stop": "long_stop",
    "stop": "long_stop",
    "stopped": "long_stop",
    "unscheduled_stop": "long_stop",
    "speed": "speed_anomaly",
    "speed_anomaly": "speed_anomaly",
    "heading_reversal": "speed_anomaly",
    "meter_tampering": "meter_tampering",
    "fare_overcharge": "fare_overcharge",
    "overcharge": "fare_overcharge",
    "sos": "sos",
    "safety": "safety",
}


def _stem(token: str) -> str:
    """Very light suffix normalization (keeps the index dependency-free)."""
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    if len(token) > 5 and token.endswith("ing"):
        token = token[:-3]
    elif len(token) > 4 and token.endswith("ed"):
        token = token[:-2]
    return token


def tokenize(text: str) -> list[str]:
    return [
        _stem(tok)
        for tok in TOKEN_RE.findall((text or "").lower())
        if len(tok) > 1 and tok not in STOPWORDS
    ]


def normalize_city(city: str | None) -> str:
    if not city:
        return ""
    cleaned = re.sub(r"[^a-z ]+", " ", city.lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    if cleaned in CITY_ALIASES:
        return CITY_ALIASES[cleaned]
    for alias, canonical in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", cleaned):
            return canonical
    return cleaned.split(" ")[0]


def normalize_anomaly_type(anomaly_type: str | None) -> str:
    if not anomaly_type:
        return ""
    key = anomaly_type.strip().lower().replace(" ", "_")
    if key in ANOMALY_ALIASES:
        return ANOMALY_ALIASES[key]
    # Support compact variants such as "off route" or "route-deviation".
    compact = key.replace("-", "_")
    if compact in ANOMALY_ALIASES:
        return ANOMALY_ALIASES[compact]
    for alias, canonical in ANOMALY_ALIASES.items():
        if alias in compact:
            return canonical
    return compact


def concepts_for_text(text: str) -> set[str]:
    lowered = (text or "").lower()
    tokens = set(tokenize(lowered))
    matched: set[str] = set()
    for concept, terms in CONCEPT_TERMS.items():
        for term in terms:
            if " " in term or "-" in term:
                if term in lowered:
                    matched.add(concept)
                    break
            elif _stem(term) in tokens:
                matched.add(concept)
                break
    return matched


def _expand_tfidf_tokens(tokens: list[str], concepts: set[str]) -> list[str]:
    expanded = list(tokens)
    for concept in concepts:
        # Add a small concept signal to lexical matching without overwhelming
        # the exact keywords in the query.
        expanded.append(f"concept_{concept}")
    return expanded


class _AdvisoryIndex:
    def __init__(self, path: Path = DATA_PATH) -> None:
        self.path = path
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.meta: dict[str, Any] = {
            "version": raw.get("version"),
            "updated": raw.get("updated"),
            "jurisdiction": raw.get("jurisdiction"),
            "disclaimer": raw.get("disclaimer"),
        }
        self.helplines: list[dict[str, Any]] = list(raw.get("helplines", []))
        self.docs: list[dict[str, Any]] = list(raw.get("advisories", []))
        self._doc_concepts: list[set[str]] = []
        self._doc_vectors: list[dict[str, float]] = []
        self._idf: dict[str, float] = {}
        self._build()

    @staticmethod
    def _doc_text(doc: Mapping[str, Any]) -> str:
        parts: list[str] = [
            str(doc.get("title", "")),
            str(doc.get("summary", "")),
            str(doc.get("content", "")),
            " ".join(str(x) for x in doc.get("keywords", [])),
            " ".join(str(x) for x in doc.get("cities", [])),
            " ".join(str(x) for x in doc.get("concepts", [])),
            " ".join(str(x) for x in doc.get("anomaly_types", [])),
            str(doc.get("category", "")),
        ]
        rules = doc.get("rules") or []
        if isinstance(rules, Iterable):
            parts.append(" ".join(str(r) for r in rules))
        return " ".join(parts)

    def _weighted_tokens(self, doc: Mapping[str, Any]) -> Counter[str]:
        counts: Counter[str] = Counter()
        for field, weight in (
            ("title", 3),
            ("keywords", 2),
            ("summary", 2),
            ("content", 1),
            ("rules", 2),
            ("cities", 1),
        ):
            value = doc.get(field)
            if isinstance(value, str):
                token_lists = [tokenize(value)]
            elif isinstance(value, Iterable):
                token_lists = [tokenize(str(item)) for item in value]
            else:
                token_lists = []
            for tokens in token_lists:
                for token in tokens:
                    counts[token] += weight
        return counts

    def _build(self) -> None:
        doc_count = len(self.docs)
        df: Counter[str] = Counter()
        doc_token_counts: list[Counter[str]] = []
        for doc in self.docs:
            text = self._doc_text(doc)
            explicit_concepts = {str(c) for c in doc.get("concepts", [])}
            concepts = explicit_concepts | concepts_for_text(text)
            self._doc_concepts.append(concepts)
            counts = self._weighted_tokens(doc)
            for concept in concepts:
                counts[f"concept_{concept}"] += 1
            doc_token_counts.append(counts)
            for token in counts:
                df[token] += 1

        self._idf = {
            token: math.log((1.0 + doc_count) / (1.0 + freq)) + 1.0
            for token, freq in df.items()
        }
        vectors: list[dict[str, float]] = []
        for counts in doc_token_counts:
            vector: dict[str, float] = {}
            for token, tf_raw in counts.items():
                tf = 1.0 + math.log(float(tf_raw))
                vector[token] = tf * self._idf.get(token, math.log(1.0 + doc_count) + 1.0)
            norm = math.sqrt(sum(value * value for value in vector.values())) or 1.0
            vectors.append({token: value / norm for token, value in vector.items()})
        self._doc_vectors = vectors

    def tfidf_score(self, query_tokens: list[str], doc_index: int) -> float:
        if not query_tokens:
            return 0.0
        q_counts = Counter(query_tokens)
        q_vector: dict[str, float] = {}
        for token, count in q_counts.items():
            tf = 1.0 + math.log(float(count))
            q_vector[token] = tf * self._idf.get(token, math.log(1.0 + len(self.docs)) + 1.0)
        q_norm = math.sqrt(sum(value * value for value in q_vector.values())) or 1.0
        doc_vector = self._doc_vectors[doc_index]
        dot = sum((value / q_norm) * doc_vector.get(token, 0.0) for token, value in q_vector.items())
        return max(0.0, min(1.0, dot))

    def _city_boost(self, city: str | None, doc: Mapping[str, Any]) -> float:
        query_city = normalize_city(city)
        if not query_city:
            return 0.0
        doc_cities = {normalize_city(str(c)) for c in doc.get("cities", [])}
        if query_city in doc_cities:
            return 0.32
        if query_city == "bengaluru" and ({"karnataka", "mysuru", "mangaluru"} & doc_cities):
            return 0.22
        if query_city in {"mysuru", "mangaluru"} and "karnataka" in doc_cities:
            return 0.22
        if "india" in doc_cities:
            return 0.06
        return 0.0

    def _anomaly_boost(self, anomaly_type: str | None, doc: Mapping[str, Any]) -> float:
        query_anomaly = normalize_anomaly_type(anomaly_type)
        if not query_anomaly:
            return 0.0
        doc_types = {str(item).lower() for item in doc.get("anomaly_types", [])}
        if query_anomaly in doc_types:
            return 0.24
        if query_anomaly == "off_route" and ({"detour", "long_stop"} & doc_types):
            return 0.12
        if query_anomaly == "long_stop" and ({"detour", "off_route"} & doc_types):
            return 0.12
        if query_anomaly == "speed_anomaly" and ({"detour", "off_route"} & doc_types):
            return 0.08
        return 0.0

    def retrieve(
        self,
        query: str = "",
        *,
        city: str | None = None,
        hour: int | None = None,
        anomaly_type: str | None = None,
        top_k: int = 3,
        min_score: float = 0.05,
    ) -> list[dict[str, Any]]:
        query_text = query or ""
        query_lower = query_text.lower()
        if hour is not None and (hour >= 22 or hour < 5):
            query_text = f"{query_text} night late night surcharge".strip()
        if city:
            query_text = f"{query_text} {city}".strip()

        query_tokens = tokenize(query_text)
        query_concepts = concepts_for_text(query_text)
        expanded_tokens = _expand_tfidf_tokens(query_tokens, query_concepts)

        intent_boost_category = ""
        if any(word in query_lower for word in ("helpline", "emergency", "police", "sos", "112", "181", "1091", "1930", "ambulance")):
            intent_boost_category = "helpline"
        elif any(
            word in query_lower
            for word in (
                "tamper", "scam", "fraud", "overcharg", "fixed fare", "not working",
                "rigged", "fast meter", "cheat", "fake receipt", "short change",
            )
        ):
            intent_boost_category = "scam"
        elif any(word in query_lower for word in ("fare", "rate", "meter", "surcharge", "tariff", "minimum")):
            intent_boost_category = "tariff"

        scored: list[dict[str, Any]] = []
        for idx, doc in enumerate(self.docs):
            tfidf = self.tfidf_score(expanded_tokens, idx)
            doc_concepts = self._doc_concepts[idx]
            semantic = (
                len(query_concepts & doc_concepts) / len(query_concepts)
                if query_concepts
                else 0.0
            )
            city_boost = self._city_boost(city, doc)
            anomaly_boost = self._anomaly_boost(anomaly_type, doc)

            time_boost = 0.0
            if hour is not None:
                local_hour = int(hour) % 24
                is_night = local_hour >= 22 or local_hour < 5
                context = str(doc.get("time_context", "all"))
                if is_night and context == "night":
                    time_boost = 0.16
                elif (20 <= local_hour < 22 or local_hour == 5) and context == "night":
                    time_boost = 0.06

            category_boost = 0.0
            doc_category = str(doc.get("category", ""))
            if intent_boost_category == "helpline":
                if doc_category == "helpline":
                    category_boost += 0.38
                elif "helpline" in doc_concepts:
                    category_boost += 0.04
            elif intent_boost_category == "scam":
                if doc_category == "scam_playbook":
                    category_boost += 0.28
                elif doc_category == "airport_scam_playbook":
                    category_boost += 0.20
            elif intent_boost_category == "tariff":
                if doc_category == "tariff":
                    category_boost += 0.22
                if "fare" in doc_concepts:
                    category_boost += 0.04
            # Airport questions should favor the airport playbook when relevant.
            airport_terms = ("airport", "terminal", "blr", "kia", "kempegowda")
            if any(term in query_lower for term in airport_terms):
                if doc_category == "airport_scam_playbook":
                    category_boost += 0.30
                elif "airport" in doc_concepts:
                    category_boost += 0.05

            metadata_boost = city_boost + anomaly_boost + time_boost + category_boost
            score = 0.55 * tfidf + 0.28 * semantic + metadata_boost
            if score < min_score or score <= 0.0:
                continue
            scored.append(
                {
                    "id": doc.get("id"),
                    "title": doc.get("title"),
                    "category": doc.get("category"),
                    "cities": doc.get("cities", []),
                    "time_context": doc.get("time_context", "all"),
                    "anomaly_types": doc.get("anomaly_types", []),
                    "score": round(score, 4),
                    "tfidf_score": round(tfidf, 4),
                    "semantic_score": round(semantic, 4),
                    "metadata_boost": round(metadata_boost, 4),
                    "summary": doc.get("summary", ""),
                    "content": doc.get("content", ""),
                    "rules": doc.get("rules", []),
                    "passenger_steps": doc.get("passenger_steps", []),
                    "sources": doc.get("sources", []),
                    "verification_note": doc.get("verification_note", ""),
                }
            )

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[: max(1, int(top_k))]


@lru_cache(maxsize=1)
def _get_index() -> _AdvisoryIndex:
    return _AdvisoryIndex()


def reload_index() -> None:
    """Clear cached index (useful after editing transit_advisories.json)."""
    _get_index.cache_clear()


def retrieve_advisories(
    query: str = "",
    *,
    city: str | None = None,
    hour: int | None = None,
    anomaly_type: str | None = None,
    top_k: int = 3,
    min_score: float = 0.05,
) -> list[dict[str, Any]]:
    """Retrieve top local advisories using hybrid TF-IDF + semantic + metadata scoring."""
    return _get_index().retrieve(
        query,
        city=city,
        hour=hour,
        anomaly_type=anomaly_type,
        top_k=top_k,
        min_score=min_score,
    )


def get_advisory_by_id(advisory_id: str) -> dict[str, Any] | None:
    """Return a copy of one local advisory record (or None when not found)."""
    for doc in _get_index().docs:
        if doc.get("id") == advisory_id:
            return dict(doc)
    return None


def get_helplines() -> list[dict[str, Any]]:
    return list(_get_index().helplines)


def knowledge_base_info() -> dict[str, Any]:
    index = _get_index()
    return {
        **index.meta,
        "document_count": len(index.docs),
        "helpline_count": len(index.helplines),
        "engine": "local_hybrid_tfidf_semantic_metadata_v1",
        "requires_external_api": False,
    }


def format_citations(results: Iterable[Mapping[str, Any]], max_items: int = 3) -> list[dict[str, Any]]:
    """Convert retrieval results into compact, UI-friendly citations."""
    citations: list[dict[str, Any]] = []
    for item in list(results)[: max_items]:
        sources = item.get("sources") or []
        citations.append(
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "category": item.get("category"),
                "score": item.get("score"),
                "summary": item.get("summary"),
                "rules": item.get("rules", []),
                "sources": sources,
                "verification_note": item.get("verification_note", ""),
            }
        )
    return citations
