# archdesign cache shapes — illustrative example

Hand-authored snippets of the three cache files for `examples/ad-example-ato`,
based on its real `ato_main.c` content: arrays shortened, bodies elided with
`…`, project key shown as `ato_9f3c21` (real value from
`build_cache_name(root_dir, "archdesign")`).

Location: `%LOCALAPPDATA%/swift-doc/Cache/` — flat, one name format:
`{projkey}_archdesign_{kind}.json`. Every `file` value is an **absolute
path**; the `…/` prefixes below elide
`C:/casco/SwiftDoc/examples/ad-example-ato/ATO_CODE/`.

Family terms: father = listed entrance, son = function he calls directly,
call site = one father→son edge in the father's body.

---

## 1. `ato_9f3c21_archdesign_functions.json`

The record-guard-mode function index. Stage 1 writes it; everything below uses
it: father validation, son lookup, description staleness checks. Globals and
types are parser-internal inputs and live in memory only. The fields serve
identity, resolution, and comparison:

- `name` + `file` → identity (the `(name, file)` key convention),
- `return_type` + `inputs` → the signature that anchors stage 3's prompt,
- `normalized_body` → the comparison text behind `body_md5` in sons.json.

Call lists are **not** stored: guards exist only in the raw source, so stage 2
re-derives call sites there — a cached `calls` list from the directive-stripped
text could only contradict it.

```jsonc
{
  "version": "0.1.0",                   // every #if branch survived parsing, guard-labeled;
                                        // the archdesign filename pins that mode, so no field states it
  "functions": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ato_main.c",
      "return_type": "void",
      "inputs": [],
      "normalized_body": "voidATO_interface_input_proc(void){Input_time_proc();Interface_adapter_evc_atp_msg_input_prepare();Other_app_msg_read();…"
      // no calls, no called_by, no conditional_macros here: stage 2's raw
      // walk re-derives call sites with their guards; depth-1 stages read
      // neither parser extra. A son's own definition-gating is not his
      // call-site condition.
    },
    {
      "name": "TIU_input_read",
      "file": "…/INTERFACE/TIU/tiu_input.c",
      "normalized_body": "…"
      // same shape, fields elided; descriptions live in sons.json,
      // under the same identity
    }
    // … every parsed function, flat list
  ]
}
```

---

## 2. `ato_9f3c21_archdesign_fathers.json`

The stage-2 product: one record per configured father, config order; **one row
per textual call occurrence**, source order (repeats collapse only at docgen).
Each row carries its enter condition from the preprocessor-guard ancestor walk
— condition vocabulary: `always` or `guards[]`, each guard the directive's own
condition text, verbatim; `#elif`/`#else` rows also carry the negations of
their chain's earlier arms, so a row's guards are exactly the condition that
must hold for that call. A father's file-wide `#ifdef` shows on every row's
condition; a son's own definition-gating is not his call-site condition. The
son's `file` is resolved here, against the functions index, and the
`_IGNORED_CALLS` baseline (`memcpy`, `memset`) is applied. There is no platform
knob anywhere — the document is the full map, every build visible. This file
rewrites every run: the raw walk is cheap and AI-free, so guard edits need no
invalidation logic.

```jsonc
{
  "version": "0.1.0",
  "fathers": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ato_main.c",
      "call_sites": [
        {
          "son": "Input_time_proc",
          "file": "…/FUNCTION/DATA/time_proc.c",
          "condition": { "always": true }
        },
        {
          "son": "Interface_adapter_evc_atp_msg_input_prepare",
          "file": "…/interface_adapter_evc.c",
          "condition": { "guards": ["PLATFORM_EVC"] }
        },
        {
          "son": "Other_app_msg_read",
          "file": "…/INTERFACE/CS/other_app_msg.c",
          "condition": { "guards": ["PLATFORM_CVC_300C"] }
        },
        {
          "son": "TIU_input_read",
          "file": "…/INTERFACE/TIU/tiu_input.c",
          "condition": { "guards": ["PLATFORM_CVC_300C"] }   // directive text kept verbatim; nothing is evaluated
        }
        // file: null → son defined outside the tree (external, kept as a row);
        // a son who is himself a listed father is flagged at docgen by joining
        // these names with the config order
      ]
    }
    // … one record per configured entrance, config order — an entrance that
    // does not resolve aborted the run before this file was written, so no
    // father record here carries an error
  ]
}
```

The same ancestor walk reads runtime arms (stage 2.x): an ordered `arms`
list beside `guards`, outermost first, kind-tagged entries — an `else` arm
as its negated text, a `default` as its negated labels:

```jsonc
{
  "son": "MMU_precise_movement_process",
  "condition": {
    "guards": ["PLATFORM_CVC_300C"],
    "arms": [
      { "kind": "if",   "text": "precise_mode_active()" },
      { "kind": "if",   "text": "!(mode == RUN)" },   // else arm: negated, in the same list
      { "kind": "loop", "text": "i < RING_SIZE", "repeat": "0+" },
      { "kind": "case", "switch": "msg_type", "arm": ["MSG_TYPE_ACK", "MSG_TYPE_NACK"] }
    ]
  }
}
```

(`arm` lists the labels attached to one body; a label-only `case` directly
above stacks in. Fallthrough across code-bearing cases is not recorded. A
test-position call under a loop carries `repeat` only.)

Commented-out calls never appear — tree-sitter sees no call node.

---

## 3. `ato_9f3c21_archdesign_sons.json`

AI descriptions, keyed to son identity: `name|file`. One son, one description,
shared by every father that calls him; edits to the entrance list leave this
file untouched. Each record's `body_md5` is the fingerprint of the
`normalized_body` **that was described** — enrich compares it against the
functions cache: equal → reuse, differ → re-describe in place. `name`/`file`
come from the key; records stay minimal.

```jsonc
{
  "version": "0.1.0",
  "sons": {
    "Input_time_proc|…/FUNCTION/DATA/time_proc.c": {
      "body_md5": "b41a72c1",
      "ai_desc": "refresh cached time input"
    },
    "TIU_input_read|…/INTERFACE/TIU/tiu_input.c": {
      "body_md5": "77e0c9d3",
      "ai_desc": "pull TIU messages into input queue"
    },
    "Other_app_msg_read|…/INTERFACE/CS/other_app_msg.c": {
      "body_md5": "9c2240aa",
      "ai_desc": "read inter-app platform messages",
      "ai_failed": false              // true → retried next run (AI_FAILED sentinel)
    }
    // ai_desc: ≤6 words, father's-perspective phrasing
  }
}
```

---

## Scope

- **Functions index fields:** identity, signature, `normalized_body` only —
  no call lists (stage 2 re-derives call sites, with their guards, from raw
  source), no `called_by`, no function-level `conditional_macros` (depth-1
  stages read neither).
- **Conditions:** `always` or `guards[]`, each an `#if`/`#ifdef` directive's
  own condition text kept verbatim (`"!PLATFORM_EVC"`, `"defined(A) &&
  !defined(B)"`). Chain arms are recorded structurally: an `#elif` row gains
  the negations of its chain's earlier arms, an `#else` row of all arms —
  wrapping text, never evaluating it, so the guards list is exactly the
  enter condition. `arms` (stage 2.x) is the runtime layer of the same
  condition object — kind-tagged entries (`if` / `loop` / `case`),
  outermost first, under the same negation rule; `always` means both
  lists are empty.
- **Unresolved entrance:** hard `fail()` at validation — loud error with
  did-you-mean hints, run aborts before analysis stages; no stub rows, no
  partial document, no downstream error branches.
- **Commented-out calls:** absent from the cache — invisible to tree-sitter.
- **No `#if 0`:** the analyzed C code is assumed free of provably-false
  literal-zero branches; the design carries no dead-code rule.
- **Plain named calls only:** the analyzed code base has no macro-wrapped
  calls, no function-pointer calls, no self-calls; an unresolved call name is
  simply an external son row.
- **No platform key:** archdesign has no `defines`; the document shows every
  build's guards side by side. Nothing in extraction or the cache needs macro
  evaluation.
