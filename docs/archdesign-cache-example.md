# archdesign cache shapes — illustrative example

Hand-authored snippets of the two cache files for `examples/ad-example-ato`,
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

The record-guard-mode function index, and the whole description store.
Stage 1 writes every structure field; stage 3 writes `ai_desc` **on the same
records**. Everything else reads it: father validation, son lookup, staleness
by body text. Globals and types are parser-internal inputs and live in memory
only. The fields serve identity, resolution, and comparison:

- `name` + `file` + `guards` → identity (the `(name, file, guards)` key
  convention — one record per `#ifdef`-variant body of a function),
- `return_type` + `inputs` → the signature that anchors stage 3's prompt,
- `normalized_body` → the comparison text behind the description carry,
- `declaration` → the definition's raw source text up to the body's opening
  `{`, outer whitespace trimmed and line endings normalized: storage class,
  return type, pointer stars, and the parameter list exactly as written
  (structure, regenerated on every extraction; absent when the body could
  not be paired to a raw definition). The document shows this instead of a
  signature reconstructed from `return_type` + `inputs`.
- `guards` (definition-site) → the chain enclosing **this body's**
  definition: `[]` unconditional, e.g. `["PLATFORM_EVC"]` on the EVC variant
  — the build(s) in which this body is the live one, and the pairing a
  docgen row uses to select which variant's description its build reads,
- `ai_desc` → the enrich fields: 简洁中文、不超过 20 字. On the record:
  what a son accomplishes from its father's perspective, or what a
  configured father (an entrance) accomplishes as the entry function it
  is. On each **input entry of a configured father**: what that input
  supplies or consumes — e.g.
  `{ "name": "ASM_ato_request_flag", "type": "OBS_BOOLEAN", "kind":
  "Global variable", "direction": "in out", "ai_desc": "ATO请求标志" }`.
  An input carries exactly `name`, `type`, `kind`, `direction` (plus this
  field) — no `type_ref`: archdesign builds no type appendix, so the
  parser's appendix code would always be empty. A field is present **only
  when it describes its object's current state** — the record's
  `normalized_body`, or the input's identity tuple `(name, kind, type,
  direction)` within an unchanged body. Extraction's graft
  carries record text on body-text equality (archdesign-local: identity
  first, body-equal rename/guard-drift fallback within one
  `(name, file)`); input text rides only the same body-equal record and
  is matched **by tuple, never by position** (globals come from a set
  union). Every previous record with a body is indexed — not only
  described ones — so input text survives even when the record's summary
  call failed. Only a successful AI call ever sets a field. Absence is
  both staleness signal and retry queue; the cache holds no hashes and no
  failure markers.

Call lists are **not** stored: guards exist only in the raw source, so stage 2
re-derives call sites there — a cached `calls` list from the directive-stripped
text could only contradict it.

```jsonc
{
  "version": "0.1.0",                   // every #if branch survived parsing, guard-labeled;
                                        // the archdesign filename pins that mode, so no field states it
  "code_stamp": "3f9a2c…",              // pipeline.code_stamp: sha256 over VERSION + every
                                        // .c/.h (path, bytes) — the freshness gate's key
  "functions": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ato_main.c",
      "return_type": "void",
      "inputs": [],
      "normalized_body": "voidATO_interface_input_proc(void){Input_time_proc();Interface_adapter_evc_atp_msg_input_prepare();Other_app_msg_read();…",
      "declaration": "void ATO_interface_input_proc(void)",
      "guards": []                      // unconditional definition
      // no calls, no called_by, no conditional_macros here: stage 2's raw
      // walk re-derives call sites with their guards; depth-1 stages read
      // neither parser extra. A son's own definition-gating is not his
      // call-site condition.
      // A configured entrance is a father record: described as an entry
      // function even when nothing in the analyzed scope calls it, and
      // every one of its input entries carries its own ai_desc.
    },
    {
      "name": "ATP_output_process",   // one file, two #ifdef-variant bodies —
      "file": "…/INTERFACE/ATP/atp_manager.c",
      "normalized_body": "GENERIC_FIFO_BIG_ELEMENTelement={0};ATP_output_cycle_msg_generate(elem…",
      "guards": ["PLATFORM_EVC"],
      "ai_desc": "队列输出EVC方向报文"    // each variant is described from,
    },                                  // and carried on, its own body
    {
      "name": "ATP_output_process",
      "file": "…/INTERFACE/ATP/atp_manager.c",
      "normalized_body": "…",
      "guards": ["PLATFORM_CVC_300C"],
      "ai_desc": "打包300C方向ATP输出"
    },
    {
      "name": "TIU_input_read",
      "file": "…/INTERFACE/TIU/tiu_input.c",
      "normalized_body": "…",
      "guards": [],
      "ai_desc": "读取TIU报文入输入队列"
    }
    // … every parsed function, flat list; described sons carry ai_desc,
    //   undescribed records omit it
  ]
}
```

---

## 2. `ato_9f3c21_archdesign_fathers.json`

The stage-2 product: one record per configured father, config order, each
also carrying a collapsed `callers` name list (unique in-tree callers, no
conditions — the doc cites them by name); **one row per textual call
occurrence** × resolved candidate file, source order (repeats collapse only
at docgen; a multi-TU son is one row per file — see below).
Each row carries its enter condition from the preprocessor-guard ancestor walk
— condition vocabulary: `guards[]` + `arms[]`, both keys on every row; each
guard is the directive's own condition text, verbatim; `#elif`/`#else` rows also carry the negations of
their chain's earlier arms, so a row's guards are exactly the condition that
must hold for that call. A father's file-wide `#ifdef` shows on every row's
condition; a son's own definition-gating is not his call-site condition. The
son's `file` is resolved here, against the functions index, and the
`_IGNORED_CALLS` baseline (`memcpy`, `memset`) is applied. There is no platform
knob anywhere — the document is the full map, every build visible. This file
rewrites on every freshness-gate miss (the raw walk is cheap and AI-free, so
guard edits need no invalidation logic); when `code_stamp` and `entrances`
still match the headers, the cached fathers ride straight into stage 3.

```jsonc
{
  "version": "0.1.0",
  "code_stamp": "3f9a2c…",              // same digest as the functions cache
  "entrances": ["ATO_interface_input_proc", "…"],  // flat config order
                                                   // (modules → entrances);
                                                   // the gate's second skip
                                                   // condition
  "fathers": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ato_main.c",
      "call_sites": [
        {
          "son": "Input_time_proc",
          "file": "…/FUNCTION/DATA/time_proc.c",
          "condition": { "guards": [], "arms": [] }
        },
        {
          "son": "Interface_adapter_evc_atp_msg_input_prepare",
          "file": "…/interface_adapter_evc.c",
          "condition": { "guards": ["PLATFORM_EVC"], "arms": [] }
        },
        {
          "son": "Other_app_msg_read",
          "file": "…/INTERFACE/CS/other_app_msg.c",
          "condition": { "guards": ["PLATFORM_CVC_300C"], "arms": [] }
        },
        {
          "son": "TIU_input_read",
          "file": "…/INTERFACE/TIU/tiu_input.c",
          "condition": { "guards": ["PLATFORM_CVC_300C"], "arms": [] }   // directive text kept verbatim; nothing is evaluated
        }
        // file: null → son defined outside the tree (external, kept as a row);
        // a son defined in several TUs — e.g. Output_sys_shutdown_proc, one
        // per-platform implementation per file — yields one row per candidate
        // file (sorted), all sharing the occurrence's condition, so each
        // variant is described and rendered;
        // a son who is himself a listed father is flagged at docgen by joining
        // these names with the config order
      ],
      // the one collapsed field: unique in-tree caller names, first
      // appearance over the sorted-file walk — the document cites callers
      // by name, so no conditions ride here (the ATO sample really shows
      // two callers for the interface procs — docgen lists them all)
      "callers": ["SRV_ActiveCycle", "KernelInterface_ActivateCycle"]
    }
    // … one record per configured entrance, config order — an entrance that
    // does not resolve aborted the run before this file was written, so no
    // father record here carries an error
  ]
}
```

The same ancestor walk reads runtime arms (stage 2.x): an ordered `arms`
list beside `guards`, outermost first, kind-tagged entries — an `else` arm
as its negated text, a `default` as the positive list of every case label
in the switch body, guarded ones included:

```jsonc
{
  "son": "MMU_precise_movement_process",
  "condition": {
    "guards": ["PLATFORM_CVC_300C"],
    "arms": [
      { "kind": "if",   "text": "precise_mode_active()" },
      { "kind": "if",   "text": "!(mode == RUN)" },   // else arm: negated, in the same list
      { "kind": "loop", "text": "for (i = 0; i < RING_SIZE; i = next(i))" },
      { "kind": "case", "switch": "msg_type", "arm": ["MSG_TYPE_ACK", "MSG_TYPE_NACK"] },
      { "kind": "default", "switch": "msg_type",
        "arm": ["MSG_TYPE_ACK", "MSG_TYPE_NACK"] }   // same labels, positive
    ]
  }
}
```

(`arm` lists the labels attached to one body; a label-only `case` directly
above stacks in. Fallthrough across code-bearing cases is not recorded. A
loop entry covers every call in its statement — body, test, or `for`
clause alike.)

Commented-out calls never appear — tree-sitter sees no call node.

---

## Scope

- **Functions index fields:** identity, signature, `normalized_body`,
  definition `guards`, plus `ai_desc` fields written in place (the
  record's own, and one per input entry on a configured father) — no
  separate description file, no hashes, no failure markers; no call lists
  (stage 2 re-derives call sites, with their guards, from raw source), no
  `called_by`, no function-level `conditional_macros` (depth-1 stages read
  neither).
- **One description store, two writers:** extraction owns structure fields,
  enrich owns the `ai_desc` fields; extraction grafts them across every
  rewrite — record text on body-text equality (identity first, body-equal
  fallback within one `(name, file)`), input text additionally on an
  unchanged identity tuple, matched by tuple — so a field is present
  exactly when it describes its object's current state.
- **`ai = "off"`:** stage 3 runs no AI and writes nothing new — carried
  descriptions survive extraction untouched, undescribed functions render
  with an empty description cell.
- **Conditions:** every row carries `guards[]` and `arms[]`; each guard is an
  `#if`/`#ifdef` directive's own condition text kept verbatim (`"!PLATFORM_EVC"`, `"defined(A) &&
  !defined(B)"`). Chain arms are recorded structurally: an `#elif` row gains
  the negations of its chain's earlier arms, an `#else` row of all arms —
  wrapping text, never evaluating it, so the guards list is exactly the
  enter condition. `arms` (stage 2.x) is the runtime layer of the same
  condition object — kind-tagged entries (`if` / `loop` / `case`),
  outermost first, under the same negation rule: loop texts are headers
  verbatim (`while (poll())`, `for (i = 0; i < n; i++)`, a do's trailing
  `while (again())`) and never negated — only bare expressions take `!`;
  a call nothing gates carries two empty lists.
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
