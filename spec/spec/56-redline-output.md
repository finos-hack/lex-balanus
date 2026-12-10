# 56 — Redline Output: Exact Changes per Dispositioned Defect

| | |
|---|---|
| **Status** | Draft 0.1 — design spec for approval BEFORE build (Program Owner asked to plan first) |
| **Date** | 2026-12-10 |
| **Owner** | Mike Hsu |
| **Audience** | Program Owner; project working group; agency counsel and drafters (the readers of the output) |
| **Companions** | `spec/30-instruction-set.md` §10 (Phase 4, Align) and §11 (Phase 5) · `spec/52-post-demo-roadmap.md` (A-3, A-4) · `workbench-app/src/workbench/crosswalk.py` (the Align spine this builds on) · ADR-024 (proposed with this spec) |
| **Decisions baked in** | Two formats: **Word tracked changes** and **side-by-side table** · Scope covers the Target Blueprint's changes **plus repeals and conforming amendments** elsewhere in the corpus · Every output is an advisory working paper, never operative text (ADR-003) |

## 1. In plain English

Today the workbench can tell you *what* is wrong with a rulebook (the Defect Register),
*what* the program decided to do about each problem (the ratified operations in the Target
Blueprint), and *where* every old provision went (the Crosswalk). It stops short of the
thing a drafter actually needs next: **the exact words to strike, the exact words to insert,
and where.**

The Redline fills that gap. For each defect that has been decided on, it produces:

- the **current text**, quoted exactly, with a pinpoint citation and a link to the source;
- the **proposed text**, worded as an amendment would be;
- the **reason**, tied to the defect, the ratified decision, and (in redesign mode) the
  objective it serves;
- the **ripple effects**: every other place in the corpus that must change to stay
  consistent (conforming amendments), and every provision that should be repealed.

It comes in two forms built from one record, so they can never disagree:

1. a **Word document with tracked changes**, which counsel can open, accept, reject and
   comment on in the tool they already use; and
2. a **side-by-side table** (current | proposed | why | authority), for reviewers who want
   to scan and filter, provided in Word and in Excel.

## 2. Where it fits

```
Defect Register ──► ratified operations ──► Target Blueprint ──► Crosswalk (built)
     (P2.5)              (P3 / P3D)             (P3.8)               (P4.3)
                                                    │
                                                    ▼
                                         REDLINE  (this spec, P4.2a)
                                         amendment-form drafts against the
                                         legacy text, one per decided defect
                                                    │
                                                    ▼
                                   Consolidated Rulebook drafting (A-4, P4.2)
                                   full rewrite by blueprint family
```

The Redline is the **amendment-form** counterpart to A-4's **consolidation-form** drafting.
A-4 rewrites the rulebook into new instruments organized by the blueprint. The Redline
leaves the existing instruments where they are and says exactly how to change them. Both
derive from the same ratified decisions. Agencies often need the amendment form first,
because it is how most changes are actually issued (for example, Federal Register
amendatory instructions), and it is a smaller, more checkable step.

Roadmap placement: a new Track A item **A-3b**, after A-3 is *helpful* but not required.
The Redline works operation by operation against legacy text, so it does not need the
materialized composite. It is a deliberate stepping stone to A-4: it builds the locator,
drafting and fidelity machinery A-4 will reuse, on a smaller and more reviewable surface.

## 3. What goes in

| Included | Source | Notes |
|---|---|---|
| Every **finalized** operation in the Target Blueprint's `operation_trace` | P3 / P3D | "Dispositioned defect" = a defect whose operation reached `final` with a logged disposition |
| **Repeals** | `REPEAL` ops; D6 (superseded, never revoked) and D8 (obsolete) defects | Whole-provision strike, with a short savings / effective-date note where needed |
| **Conforming amendments** | Sweep of the whole frozen corpus (§5.3) | Places outside the primary target that cite, define, or depend on what changed |
| **Parked items** (refactor mode) | Redesign Backlog | Listed in an appendix with current text and the finding only. **No proposed text.** Refactor mode does not draft changes it refused to make |

Excluded: anything not yet dispositioned, rejected operations, and exploration branches
(ADR-019). An item reopened after the Redline is built marks the Redline stale (§7).

## 4. The record: one Redline entry

Everything renders from one structured artifact, `governed/redline/redline_set.json`
(schema `schemas/redline_set.schema.json`, to be added in the build). One entry per change:

| Field | Meaning |
|---|---|
| `entry_id` | `RL-001`… stable across rebuilds |
| `kind` | `amend` · `repeal` · `conforming` · `insert` (new provision, from `INTRODUCE`) |
| `op_ref`, `defect_ref` | The ratified operation and the defect it resolves; a conforming entry also names its **parent** entry |
| `instrument` | Manifest item and its locator (e.g. `12 CFR 201`) |
| `pinpoint` | Exact location: section path (e.g. `§ 201.4(a)(2)`), plus character offsets into the frozen corpus text |
| `current_text` | Verbatim span from the frozen corpus text. Must match byte-for-byte (checked) |
| `proposed_text` | The replacement wording; empty for a repeal |
| `amendatory_instruction` | One line in drafting style: "In § 201.4, revise paragraph (a)(2) to read as follows:" |
| `effect_class` | Copied from the ratified operation; never re-decided here |
| `objective_hook` | Redesign mode: the Mandate objective served |
| `rationale` | Plain-language reason, from the operation's rationale |
| `citations` | Every authority relied on, each with quote, pinpoint and link |
| `legal_vehicle` | `administrative` · `rulemaking` · `legislation`, from the amendability tier (P0.4, P5.1) |
| `review` | Drafting status and the reviewer's disposition (§6) |
| `provenance` | Manifest hash, Target Blueprint hash, model used, prompt version, timestamp |

## 5. How it is built

### 5.1 Pinpoint locators (deterministic)

Today's citations carry a verified **quote** and an item ID, but not a section number. A
redline needs both. Step one parses each frozen corpus text into a section tree (CFR,
U.S.C., and numbered-guidance patterns first; a generic heading parser as fallback), then
finds each cited quote inside it to get its section path and offsets.

Links: the manifest URL where one exists; otherwise a deep link built from the locator
for sources with stable public addresses (eCFR for CFR sections, the U.S. Code site for
statutes); otherwise the locator text alone, shown as "no public link". A quote that
cannot be located is a blocking error for that entry, not a guess.

Some sources are in the manifest but their text is not held in the corpus (for example
FINRA notices, which are not redistributed). Entries against them show a placeholder for
the current text, link to the source, and record the quote check as not possible
(`quote_match: null`). The reviewer must check those entries against the source.

### 5.2 Drafting the proposed text (model-assisted, tightly bounded)

For each finalized operation, the model receives the operation, its rationale and
citations, and the exact current text at the pinpoint, and must return only the
replacement span. Constraints:

- **Smallest sufficient edit.** Change only the words the operation requires; preserve
  the instrument's numbering, defined terms and style.
- **No new substance.** The draft may not add duties, thresholds or exceptions that the
  operation does not carry.
- Repeals and pure cross-reference fixes are drafted **deterministically**, without a model.

### 5.3 Conforming sweep (deterministic search, model-assisted wording)

After the primary entries exist, the workbench searches the whole frozen corpus for
anything that depends on what changed:

- citations to a repealed, renumbered or relocated provision;
- uses of a term whose definition was canonicalized, substituted or retired;
- provisions that restate a duty that was merged elsewhere.

Each hit becomes a candidate `conforming` entry linked to its parent. The search is
deterministic and complete; only the replacement wording uses the model. A hit that
does not need a change is dismissed with a recorded reason, so the sweep's coverage is
visible.

### 5.4 Fidelity check (the honesty test)

Every drafted entry is checked before a person sees it:

1. **Quote check:** `current_text` matches the frozen corpus exactly.
2. **Effect check:** the change is re-classified against the same baseline used in
   Phase 3 (`baseline_set_for`). If the draft's effect is stronger than the ratified
   operation's (for example the operation was `clarify` and the draft reads as `change`),
   the entry is flagged **Deviation** and cannot be accepted without a logged ⚖ decision.
   In refactor mode a `change`-class draft is always rejected back for redrafting.
3. **Coverage check:** every finalized operation produced at least one entry, or a
   recorded reason why it needs no text change (some operations only affect the blueprint).

This is a smaller version of A-4's draft → re-distill → diff loop.

## 6. Human review

Drafted text is a proposal until a person accepts it, on the record.

| Entry | Who disposes (⚖) |
|---|---|
| `codify` / `clarify` / `fill_gap` amendments, conforming amendments, repeals | Policy Reviewer |
| `change`-class amendments (redesign mode) | Principal or named delegate, as for the underlying operation |
| Any entry flagged Deviation | Program Owner |

Dispositions are accept · modify (reviewer edits the proposed text, kept as a new version)
· reject (back to drafting, or the operation is reopened in Phase 3). Each is a Decision
Log entry with `identity_assurance` per ADR-023. The Redline is **issued** only when
every entry is accepted or modified; until then, exports say **DRAFT — under review**.

## 7. The two outputs

### 7.1 Word with tracked changes (`redline-<program>.docx`)

- One section per instrument, in instrument order; within each, entries in provision order.
- Real Word revisions (`w:ins` / `w:del`), so **Accept / Reject** works natively. The
  revision author is "Lex Balanus (proposal)"; a reviewer's later edits show under their
  own name.
- Each change carries a **Word comment** with the entry ID, defect, effect class,
  objective hook, rationale and citations (as links).
- Repeals show the whole provision struck, with the comment giving the reason.
- Conforming entries sit at their own location, with a comment naming the parent entry.
- Front matter: program, mode, manifest and Target Blueprint hashes, issue status, and the
  standing notice: *"Advisory working paper prepared with AI assistance. Not operative text.
  Every change traces to a recorded human decision."*
- Only the changed provisions plus enough surrounding text for context are shown, not the
  whole instrument. A full-instrument option is a later addition.

The existing `python-docx` dependency covers this; tracked revisions and comments are
written as raw WordprocessingML, as `defect_report.py` already does for other elements.

### 7.2 Side-by-side table (`redline-<program>-table.docx` and `.xlsx`)

Landscape Word table, and the same rows in Excel for filtering:

| Entry | Instrument & pinpoint | Current text | Proposed text | Why (defect, effect class, objective) | Authority & links | Vehicle | Status |
|---|---|---|---|---|---|---|---|

Within the Proposed column, inserted words are underlined and deleted words struck, so
the table is readable on its own. Conforming and repeal rows are grouped under their
parent. Excel adds filters by instrument, kind, effect class, vehicle and status.

Both outputs also appear in the program's download package and as a read-only view in
the app, beside the Crosswalk.

## 8. Rules this spec adds

- **RL-1 — Derived, never free-hand.** Every entry traces to a finalized operation (or is a
  conforming entry with a parent). No one, human or model, adds a change in the Redline
  that is not in the ratified record. Changes start in Phase 3.
- **RL-2 — Exact quotes.** Current text is verbatim from the frozen corpus, checked by
  machine.
- **RL-3 — No silent ripples.** Every conforming-sweep hit is either an entry or a
  dismissal with a reason.
- **RL-4 — Vehicle is visible.** Entries touching fixed-constraint tiers (for example
  statutes) are labeled `legislation` and shown as recommendations to the body that can
  enact them, never as amendments the Authority can make itself.
- **RL-5 — Stale means stale.** If the Target Blueprint, manifest or any underlying
  disposition changes, the Redline is marked stale and must be rebuilt and re-reviewed for
  the affected entries.

**ADR-024** (proposed with this spec) records why RL-1 is consistent with OR-2's ban on
"direct legacy-provision editing": the Redline does not edit legacy text, it *expresses*
ratified blueprint changes in amendment form against that text.

## 9. Build plan (for later approval)

| Step | What | Size |
|---|---|---|
| R1 | Section parser and pinpoint locators; link building | M |
| R2 | Redline record, schema, deterministic repeal and cross-reference entries | S |
| R3 | Model drafting of proposed text, with quote, effect and coverage checks | M |
| R4 | Conforming sweep | M |
| R5 | Review screen and Decision Log wiring | S–M |
| R6 | Word tracked-changes export, side-by-side table (Word and Excel) | M |

Shipped as a **minor** app release (new feature; existing programs still work). The three
published example programs get a Redline built as the demonstration.

## 10. Open questions for the Program Owner

1. **Drafting style.** Default to U.S. federal amendatory-instruction style ("revise
   paragraph (a) to read as follows")? Other jurisdictions would need a style option.
2. **Context shown in Word.** Changed provisions plus surrounding context (proposed), or
   the full text of each affected instrument?
3. **Guidance documents.** Many corpus items are guidance or reports without numbered
   sections. Should the Redline treat these as amendable (paragraph-level pinpoints), or
   list them only as "withdraw or update" recommendations?
4. **Sources with no public link.** Accept "locator only" for those, or should the build
   try to find and record URLs in the manifest first?
