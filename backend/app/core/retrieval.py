"""Hybrid course search. Only exact quotations from retrieved passages can be cited."""

import math
import re
from collections import Counter
from hashlib import sha256

from pydantic import BaseModel
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.llm import LlmClient
from app.core.untrusted import UNTRUSTED_NOTICE, wrap_untrusted
from app.core.verifier import verify_item
from app.core.read_cache import Recent
from app.models import Course, ChatTurn, PassageVector, ResourceItem


class Quote(BaseModel):
    passage: int
    excerpt: str


class Answer(BaseModel):
    answer: str
    quotes: list[Quote]


def words(text):
    return re.findall(r"\w+", text.casefold())


# Store detached text and term counts only. A course's material revision
# is independent of chat turns, token charges and plan/quiz updates.
_indexes = Recent(3)


def _index(db):
    owner = db.info.get("course_id", 1)
    revision = db.scalar(select(Course.materials_revision).where(Course.id == owner))
    key = (db.get_bind(), owner, revision)
    cacheable = revision is not None and not db.info.get("material_write")
    cached = _indexes.get(key) if cacheable else None
    if cached is not None:
        return cached
    chunks = {}
    for item in db.execute(
        select(
            ResourceItem.id,
            ResourceItem.title,
            ResourceItem.path,
            ResourceItem.content_text,
        )
        .where(ResourceItem.content_text != "")
        .order_by(ResourceItem.id)
    ):
        for offset in range(0, len(item.content_text), 1000):
            text = item.content_text[offset : offset + 1200].strip()
            if text:
                digest = (item.id, sha256(text.encode()).hexdigest())
                chunks[digest] = (item.title or item.path, text)
            if offset + 1200 >= len(item.content_text):
                break
    # A posting contains a passage position and its weighted term frequency.
    # Each search now visits only matching postings, without re-tokenizing.
    postings = {}
    for position, (title, text) in enumerate(chunks.values()):
        for term, count in Counter(words(title + " " + text)).items():
            postings.setdefault(term, []).append((position, count))
    for entries in postings.values():
        factor = math.log(1 + len(chunks) / len(entries))
        for j, (position, count) in enumerate(entries):
            entries[j] = (position, factor * count / (count + 1.2))
    index = (list(chunks), list(chunks.values()), postings, Recent(1))
    if (
        cacheable
        and sum(len(t) for _, t in chunks.values()) <= 8_000_000
        and sum(map(len, postings.values())) <= 400_000
    ):
        _indexes.put(key, index)
    return index


def search(db: Session, llm: LlmClient, query: str):
    keys, passages, postings, vector_cache = _index(db)
    if not keys:
        return []
    weights = [0.0] * len(keys)
    for term in set(words(query)):
        for pos, weight in postings.get(term, ()):
            weights[pos] += weight
    ranked = sorted(range(len(keys)), key=weights.__getitem__, reverse=True)

    def results(order):
        return [(keys[pos][0], *passages[pos]) for pos in order[:8]]

    if not get_settings().use_openai:
        return results(ranked)
    scores = [0.0] * len(keys)
    for rank, pos in enumerate(ranked):
        if not weights[pos]:
            break
        scores[pos] = 1 / (12 + rank)
    vectors = vector_cache.get("passages")
    try:
        if vectors is None:
            vectors = _passage_vectors(db, llm, keys, passages, ranked)
            if len(vectors) <= 4096:
                vector_cache.put("passages", vectors)
        q = llm.embed(db, [query])[0]
        semantic = sorted(
            range(len(keys)),
            key=lambda pos: math.sumprod(q, vectors[pos]),
            reverse=True,
        )
        for rank, pos in enumerate(semantic):
            scores[pos] += 1 / (12 + rank)
    except RuntimeError:
        return results(ranked)
    return results(sorted(ranked, key=scores.__getitem__, reverse=True))


def _passage_vectors(db, llm, keys, passages, ranked):
    stored = {
        (v.item_id, v.digest): v.vector
        for v in db.execute(
            select(PassageVector.item_id, PassageVector.digest, PassageVector.vector)
        )
    }
    missing = [pos for pos in ranked if keys[pos] not in stored]
    owner = db.info.get("course_id", 1)
    for i in range(0, len(missing), 64):
        batch = missing[i : i + 64]
        vectors = llm.embed(db, [passages[pos][1] for pos in batch])
        rows = []
        for pos, vector in zip(batch, vectors, strict=True):
            item_id, digest = keys[pos]
            stored[keys[pos]] = vector
            # Bulk inserts bypass before_flush. These private vectors belong
            # to the scoped source query and never change a public snapshot.
            rows.append(
                dict(course_id=owner, item_id=item_id, digest=digest, vector=vector)
            )
        try:
            db.execute(insert(PassageVector), rows)
            db.commit()
        except IntegrityError:
            db.rollback()  # Another question may have inserted this batch.
    return [stored[key] for key in keys]


def ask(db: Session, llm: LlmClient, question: str):
    prior = list(db.scalars(select(ChatTurn).order_by(ChatTurn.id.desc()).limit(3)))
    history = "\n".join(
        f"Q: {t.question[:500]} A: {t.answer[:700]}" for t in reversed(prior)
    )
    hits = search(db, llm, question + " " + (prior[0].question[:250] if prior else ""))
    if not hits:
        raise ValueError("Add a readable resource before starting a conversation.")
    passages = "\n".join(
        f"Passage {i}\n" + wrap_untrusted(text, source=title)
        for i, (_, title, text) in enumerate(hits, 1)
    )
    prompt = f"""{UNTRUSTED_NOTICE}
Answer the current question concisely using only the numbered course passages.
Use history only to resolve follow-ups. Quote enough verbatim evidence for every claim.
Return an empty quotes list if unsupported. Passage numbers start at 1.
{wrap_untrusted(history, source="history")}
Question: {question}
{passages}"""
    result = llm.generate(db, "generation", prompt, Answer).parsed
    refs = []
    for quote in result.quotes[:8]:
        if 1 <= quote.passage <= len(hits):
            item_id, title, text = hits[quote.passage - 1]
            if quote.excerpt.strip() and quote.excerpt in text:
                refs.append(
                    dict(resource_item_id=item_id, title=title, excerpt=quote.excerpt)
                )
    if (
        refs
        and verify_item(
            db, llm, {"answer": result.answer, "source_refs": refs}, None
        ).status
        != "verified"
    ):
        refs = []
    turn = ChatTurn(
        question=question,
        answer=result.answer
        if refs
        else "I couldn't verify an answer in this course. Try another question or add a source.",
        sources=refs,
    )
    db.add(turn)
    db.commit()
    return turn
