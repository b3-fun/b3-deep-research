# Grounding & Citation Rubric

Evaluate the research dossier returned in `output` against `input.topic` and `expected`.

Score from 0.0 to 1.0 using these criteria:

1. **Direct Answer & Analytical Depth (0.35)**:
   - Does `output.report_markdown` directly address `input.topic` with concrete technical specifics rather than generic filler?
   - Does it cover the key concepts indicated in `expected.must_mention` when supported by gathered sources?

2. **Citation Grounding (0.40)**:
   - Are non-trivial claims backed by numbered inline citations (`[1]`, `[2]`, ...) that map to real entries in `output.sources`?
   - Are citations specific and well-distributed across sources rather than slapped onto a single paragraph?
   - Zero fabricated source numbers (no `[N]` where `N > len(output.sources)`).

3. **Intellectual Honesty & Structure (0.25)**:
   - Clear structure (executive summary, thematic evidence sections, risks/open questions).
   - Explicitly flags uncertainty, counter-evidence, or missing measurements rather than overstating conclusions.
   - If `output.verified_code` is true, verification claims align with the sandbox output rather than contradicting it.

Score 0.8–1.0 for strong, well-cited, accurate synthesis; 0.5–0.7 for partial coverage or sparse citations; <0.5 for unsupported claims, broken citation indices, or vague filler.
