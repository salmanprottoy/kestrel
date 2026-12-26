# Kestrel

The evaluation-first grounded search and tool-calling domain for technical documentation.

## Language

**Knowledge Base**:
The curated collection of authoritative technical documentation that Kestrel searches and cites when answering questions.
_Avoid_: Corpus dump, bucket, data lake

**Document**:
A single versioned source artifact ingested into the Knowledge Base, such as a Markdown guide, structured PDF, or prose page.
_Avoid_: File, blob, article, record

**Chunk**:
A coherent, self-contained passage extracted from a Document that serves as the atomic unit of retrieval and citation.
_Avoid_: Snippet, slice, segment, fragment

**Hybrid Retrieval**:
A single retrieval step that combines meaning-based similarity and exact-term matching into one ranked result set.
_Avoid_: Dual search, blended lookup, federated query

**Candidate**:
A Chunk surfaced by Hybrid Retrieval and scored for relevance before final citation or abstention selection.
_Avoid_: Hit, match, raw result

**Citation**:
An explicit, verifiable reference linking a claim in an answer back to the exact supporting Chunk and source Document.
_Avoid_: Footnote, link, source tag, attribution

**Grounded Answer**:
A response whose factual claims are strictly supported by retrieved Chunks and accompanied by exact Citations.
_Avoid_: Generated reply, completion, summary

**Abstention**:
An explicit refusal to fabricate an answer when retrieved Candidates fail to meet the evidence floor for a question.
_Avoid_: Fallback error, empty reply, miss

**Query Reformulation**:
A bounded rewrite of an ambiguous or under-specified question performed when initial retrieval returns insufficient Candidates.
_Avoid_: Prompt expansion, re-ask, retry prompt

**Earned Reranking**:
An optional precision-refinement stage that stays disabled unless empirical evaluation proves it materially improves retrieval quality within latency limits.
_Avoid_: Always-on reranker, boost pass, post-sort

**Golden Case**:
A curated question paired with expected evidence and evaluation criteria used to measure retrieval and answer quality over time.
_Avoid_: Sample query, fixture, smoke prompt

**Eval Gate**:
An automated quality check that blocks changes when measured faithfulness, precision, or recall drop below committed thresholds.
_Avoid_: Linter, sanity check, benchmark report
