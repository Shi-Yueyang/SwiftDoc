# archdesign cache shapes — illustrative example

Hand-authored snippets of the three cache files for `examples/ad-example-ato`,
based on its real `ato_main.c` content: arrays shortened, bodies elided with
`…`, project key shown as `ato_9f3c21` (real value from
`build_cache_name(root_dir, "archdesign")`).

Location: `%LOCALAPPDATA%/swift-doc/Cache/` — flat, one name format:
`{projkey}_archdesign_{kind}.json`.

Family terms: father = listed entrance, son = function he calls directly,
call site = one father→son edge in the father's body.

---

## 1. `ato_9f3c21_archdesign_functions.json`

The record-guard-mode function index. Stage 1 writes it; everything below uses
it: father validation, son lookup, description staleness checks. Globals and
types are parser-internal inputs and live in memory only. Each record is the
pure `shared/parser` product — the fields serve identity, resolution, and
comparison:

- `name` + `file` → identity (the `(name, file)` key convention),
- `return_type` + `inputs` → the signature that anchors stage 3's prompt,
- `calls` → the raw edge list fathers.json interprets,
- `normalized_body` → the comparison text behind `body_md5` in sons.json.

```jsonc
{
  "version": "0.1.0",                   // every #if branch survived parsing, guard-labeled;
                                        // the archdesign filename pins that mode, so no field states it
  "functions": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ad-example-ato/ato_main.c",
      "return_type": "void",
      "inputs": [],
      "calls": [
        "Input_time_proc",
        "Interface_adapter_evc_atp_msg_input_prepare",
        "Other_app_msg_read",
        "TIU_input_read",
        "RAW_device_msg_read",
        "NVRAM_Info_read"
      ],
      "normalized_body": "voidATO_interface_input_proc(void){Input_time_proc();#ifdefPLATFORM_EVC…"
      // no called_by / conditional_macros here: depth-1 stages read neither.
      // A father's file-wide #ifdef shows on every row's condition; a son's
      // own definition-gating is not his call-site condition.
    },
    {
      "name": "TIU_input_read",
      "file": "…/ad-example-ato/INTERFACE/TIU/tiu_input.c",
      "calls": ["TIU_msg_queue_push", "TIU_crc_check"],
      "normalized_body": "…"
      // descriptions for this record live in sons.json, under the same identity
    }
    // … every parsed function, flat list
  ]
}
```

---

## 2. `ato_9f3c21_archdesign_fathers.json`

The stage-2 product: one record per configured father, config order; rows in
source order. Each row carries its enter condition from the preprocessor-guard
ancestor walk — v1 vocabulary: `always` or `guards[]`, each guard the directive's
own condition text. Staleness is direct data: the `version` field and the
father-name sequence, compared against the current config at load; a mismatch
means recompute. There is no platform knob anywhere — the document is the full
map, every build visible.

```jsonc
{
  "version": "0.1.0",
  "fathers": [
    {
      "name": "ATO_interface_input_proc",
      "file": "…/ad-example-ato/ato_main.c",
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
    },
    {
      "name": "SDMU_input_process",
      "file": null,
      "error": "not found in tree — did you mean SDMU_output_process?",
      "call_sites": []
      // unresolved father: stderr warning + this stub row renders as a "not
      // found" section, and the run ends with exit 1 — never silently missing
    }
    // … one record per configured entrance, config order
  ]
}
```

**Beyond v1.** The same ancestor walk later grows these condition kinds; the
schema is built so they slot in beside `guards`:

```jsonc
{
  "son": "MMU_precise_movement_process",
  "condition": {
    "guards": ["PLATFORM_CVC_300C"],
    "ifs": ["precise_mode_active()", "session_state != IDLE"],  // outermost first
    "loop": false,
    "case": "MSG_TYPE_ACK",
    "else_of": "mode == RUN"
  }
}
```

Commented-out and `#if 0` calls never appear — tree-sitter sees no call node in
the first, and provably-false branches are dropped at extraction (dead code is
not architecture).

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

## v1 scope

- **Functions index fields:** identity, signature, `calls`, `normalized_body`
  only — `called_by` and function-level `conditional_macros` are not written
  (depth-1 stages read neither).
- **Conditions:** `always` or `guards[]`, each an `#if`/`#ifdef` directive's
  own condition text kept verbatim (`"!PLATFORM_EVC"`, `"defined(A) &&
  !defined(B)"`). Nothing evaluates them. `if` / `case` / `loop` / `else_of`
  are the next kinds the walk will emit; the schema reserves room beside
  `guards` for them.
- **Unresolved father:** stderr warning + a "not found" stub section + exit 1,
  so a typo can render but never ship silently.
- **`#if 0` and commented-out calls:** absent from the cache. The first is
  dropped at extraction as dead code; the second is invisible to tree-sitter.
- **No platform key:** archdesign has no `defines`; the document shows every
  build's guards side by side. Nothing in extraction or the cache needs macro
  evaluation.
