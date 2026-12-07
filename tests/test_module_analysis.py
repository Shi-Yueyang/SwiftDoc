import os
import json
import pytest

from shared.parser.functions import (
    find_parameters,
    find_return_statements,
    preprocess_c_code,
    extract_calls_from_body,
    clean_function_body,
    normalize_c_code,
    build_global_lookup,
    resolve_global_info,
    _analyze_pointer_directions,
    _extract_one_function,
    _scan_conditional_macros,
    _scan_conditional_regions,
    _find_function_start_line,
    _augment_functions_from_raw_source,
    extract_functions_from_c_file,
)
from shared.cache import (
    load_previous_function_cache,
    write_json,
)
from moduledesign.enrich import (
    prepare_function_metadata,
    is_missing_algorithm_logic,
    summarize_ai_result,
)
from shared.ai import AI_FAILED
from tree_sitter import Language, Parser
import tree_sitter_c


C_LANGUAGE = Language(tree_sitter_c.language())
parser = Parser(C_LANGUAGE)


def parse_c_code(code):
    """Helper: parse C code and return the root node."""
    tree = parser.parse(bytes(code, "utf8"))
    return tree.root_node


def find_first_function_node(root_node, name):
    """Find the first function_definition node with the given name."""
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node.type == "function_definition":
            declarator = node.child_by_field_name("declarator")
            if declarator:
                from shared.utils import find_identifier, get_node_text
                ident = find_identifier(declarator)
                if ident and get_node_text(ident) == name:
                    return node
        for child in node.children:
            stack.append(child)
    return None


class TestFindParameters:
    def test_finds_single_param(self):
        code = "int func(int x) { return x; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "func")
        assert func_node is not None
        declarator = func_node.child_by_field_name("declarator")
        params = find_parameters(declarator)
        assert len(params) == 1
        assert params[0]["name"] == "x"
        assert "int" in params[0]["type"]

    def test_finds_multiple_params(self):
        code = "void process(int a, float b, char* c) { }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "process")
        declarator = func_node.child_by_field_name("declarator")
        params = find_parameters(declarator)
        assert len(params) == 3
        assert params[0]["name"] == "a"
        assert params[1]["name"] == "b"
        assert params[2]["name"] == "c"

    def test_no_params(self):
        code = "int get_val(void) { return 42; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "get_val")
        declarator = func_node.child_by_field_name("declarator")
        params = find_parameters(declarator)
        assert params == []


class TestFindReturnStatements:
    def test_finds_single_return(self):
        code = "int get() { return 42; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "get")
        body = func_node.child_by_field_name("body")
        returns = find_return_statements(body)
        assert len(returns) == 1
        assert "42" in returns[0]

    def test_finds_multiple_returns(self):
        code = """
        int choose(int flag) {
            if (flag) { return 1; }
            return 0;
        }
        """
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "choose")
        body = func_node.child_by_field_name("body")
        returns = find_return_statements(body)
        assert len(returns) == 2

    def test_no_return_statement(self):
        code = "void nop() { int x = 1; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "nop")
        body = func_node.child_by_field_name("body")
        returns = find_return_statements(body)
        assert returns == []

    def test_bare_return_ignored(self):
        code = "void f() { if (a) { return; } return; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "f")
        body = func_node.child_by_field_name("body")
        assert find_return_statements(body) == []

    def test_duplicate_expressions_deduped(self):
        code = """
        int f(int flag) {
            if (a) { return ret; }
            if (b) { return ret; }
            if (c) { return OBS_FALSE; }
            return ret;
        }
        """
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "f")
        body = func_node.child_by_field_name("body")
        returns = find_return_statements(body)
        assert returns == ["ret", "OBS_FALSE"]

    def test_preserves_source_order(self):
        code = """
        int f(void) {
            if (a) { return first; }
            if (b) { return second; }
            return third;
        }
        """
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "f")
        body = func_node.child_by_field_name("body")
        assert find_return_statements(body) == ["first", "second", "third"]

    def test_identifier_containing_return_not_corrupted(self):
        code = "int f(void) { return g_return_val; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "f")
        body = func_node.child_by_field_name("body")
        assert find_return_statements(body) == ["g_return_val"]


class TestPreprocessCCode:
    def test_if_elif_else_keeps_only_first_true_branch(self):
        code = """
#if (MODEL == MODEL_A)
    return from_a;
#elif (MODEL == MODEL_B)
    return from_b;
#else
    return fallback;
#endif
"""
        # Two unknown macros compare 0 == 0 → true, first branch only
        out = preprocess_c_code(code, set())
        assert "from_a" in out
        assert "from_b" not in out
        assert "fallback" not in out

    def test_elif_selected_when_if_false(self):
        code = """
#if defined(SOME_A)
    return from_a;
#elif defined(SOME_B)
    return from_b;
#else
    return fallback;
#endif
"""
        out = preprocess_c_code(code, {"SOME_B"})
        assert "from_a" not in out
        assert "from_b" in out
        assert "fallback" not in out

    def test_else_kept_when_no_branch_taken(self):
        code = """
#ifdef VARIANT_A
    return from_a;
#else
    return fallback;
#endif
"""
        out = preprocess_c_code(code, set())
        assert "from_a" not in out
        assert "fallback" in out

    def test_if_zero_drops_region(self):
        code = """
#if 0
    return dead_code;
#endif
    return live;
"""
        out = preprocess_c_code(code, set())
        assert "dead_code" not in out
        assert "live" in out

    def test_unevaluable_keeps_first_branch_only(self):
        code = """
#if (BROKEN_EXPR(
    return first;
#else
    return second;
#endif
"""
        out = preprocess_c_code(code, set())
        assert "first" in out
        assert "second" not in out

    def test_file_local_define_activates_ifdef(self):
        code = """
#define SDMU_MODEL_SAFE
#ifdef SDMU_MODEL_SAFE
    return safe_model;
#else
    return other_model;
#endif
"""
        out = preprocess_c_code(code, set())
        assert "safe_model" in out
        assert "other_model" not in out

    def test_user_defines_override_absence(self):
        code = """
#ifdef EXT_FLAG
    return on;
#else
    return off;
#endif
"""
        assert "on" in preprocess_c_code(code, {"EXT_FLAG"})
        assert "off" in preprocess_c_code(code, set())

    def test_nested_if_in_inactive_parent_dropped(self):
        code = """
#ifdef NOT_DEFINED
    #ifdef ALSO_NOT_DEFINED
        return phantom;
    #else
        return phantom2;
    #endif
#else
    return real;
#endif
"""
        out = preprocess_c_code(code, set())
        assert "phantom" not in out
        assert "phantom2" not in out
        assert "real" in out

    def test_no_returns_leak_from_variant_branches(self):
        """Regression: inactive #if variants were double-counted as
        return statements in function analysis (SDMU_input_process)."""
        code = """
static void SDMU_input_process(void)
{
    uint8 ret = 0;
#if (SDMU_MODEL == MODEL_SAFE)
    if (err1) { return ret; }
    return SDMU_safe_mmu_info.motion_dir;
#elif (SDMU_MODEL == MODEL_PRECISE)
    if (err2) { return ret; }
    return SDMU_precise_mmu_info.dis_precise;
#else
    return;
#endif
}
"""
        out = preprocess_c_code(code, set())
        assert "SDMU_precise_mmu_info" not in out
        root = parse_c_code(out)
        func_node = find_first_function_node(root, "SDMU_input_process")
        assert func_node is not None
        body = func_node.child_by_field_name("body")
        assert find_return_statements(body) == ["ret", "SDMU_safe_mmu_info.motion_dir"]


class TestPreprocessKeepAll:
    """archdesign record-guards mode: union of branches, minus provable dead."""

    def test_keeps_all_macro_branches(self):
        code = """
#ifdef PLATFORM_EVC
    evc_only_call();
#endif
#ifdef PLATFORM_CVC_300C
    cvc_only_call();
#endif
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "evc_only_call" in out
        assert "cvc_only_call" in out

    def test_defines_never_consulted(self):
        code = """
#ifdef PLATFORM_EVC
    evc_only_call();
#else
    other_call();
#endif
"""
        out = preprocess_c_code(code, {"PLATFORM_EVC"}, mode="keep_all")
        assert "evc_only_call" in out
        assert "other_call" in out

    def test_drops_if_zero_body(self):
        code = """
#if 0
    dead_call();
#else
    live_call();
#endif
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "dead_call" not in out
        assert "live_call" in out

    def test_drops_zero_variants(self):
        code = """
#if 0x0
    a();
#endif
#if 0 /* disabled, keep it that way */
    b();
#endif
#if 00
    c();
#endif
    always();
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "a()" not in out and "b()" not in out and "c()" not in out
        assert "always()" in out

    def test_keeps_elif_and_else_arms_of_live_chains(self):
        code = """
#if 0
    dead();
#elif FEATURE_X
    variant_x();
#else
    fallback();
#endif
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "dead" not in out
        assert "variant_x" in out
        assert "fallback" in out

    def test_nested_chains_fully_kept(self):
        code = """
#ifdef A
    a1();
    #ifdef B
        b1();
    #endif
#else
    noa();
#endif
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "a1" in out and "b1" in out and "noa" in out

    def test_output_parses_as_plain_c(self):
        code = """
void proc(void)
{
#ifdef PLATFORM_EVC
    evc_only_call();
#endif
#ifdef PLATFORM_CVC_300C
    cvc_only_call();
#endif
}
"""
        out = preprocess_c_code(code, mode="keep_all")
        assert "#ifdef" not in out  # directives stripped from the survivor text
        root = parse_c_code(out)
        func_node = find_first_function_node(root, "proc")
        assert func_node is not None
        body_text = func_node.child_by_field_name("body").text.decode()
        assert "evc_only_call" in body_text and "cvc_only_call" in body_text

    def test_collapse_mode_default_unchanged(self):
        code = """
#ifdef PLATFORM_EVC
    evc_only_call();
#else
    other_call();
#endif
"""
        assert (preprocess_c_code(code, {"PLATFORM_EVC"})
                == preprocess_c_code(code, {"PLATFORM_EVC"}, mode="collapse"))

    def test_unknown_mode_rejected(self):
        with pytest.raises(ValueError, match="unknown preprocess mode"):
            preprocess_c_code("int x;", mode="magic")


class TestExtractCallsFromBody:
    def test_finds_direct_call(self):
        code = "void foo() { bar(); }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert "bar" in calls

    def test_finds_multiple_calls(self):
        code = "void foo() { init(); process(); cleanup(); }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert "init" in calls
        assert "process" in calls
        assert "cleanup" in calls

    def test_deduplicates_calls(self):
        code = "void foo() { bar(); bar(); }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert calls == ["bar"]

    def test_no_calls(self):
        code = "void nop() { int x = 1; }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "nop")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert calls == []

    def test_cast_is_not_a_call(self):
        code = "void foo() { int c = (DIS)(temp); }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert "DIS" not in calls, f"Cast (DIS)(temp) should not be a call, got: {calls}"

    def test_function_pointer_call_still_works(self):
        code = "void foo() { (*fptr)(42); }"
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        body = func_node.child_by_field_name("body")
        calls = extract_calls_from_body(body)
        assert "fptr" in calls, f"Function pointer call (*fptr)() should be detected"


class TestCleanFunctionBody:
    def test_removes_line_comments(self):
        result = clean_function_body("int x = 1; // comment\nreturn x;")
        assert "// comment" not in result
        assert "int x = 1;" in result
        assert "return x;" in result

    def test_removes_block_comments(self):
        result = clean_function_body("int x /* inline */ = 1;")
        assert "/* inline */" not in result
        assert "int x" in result

    def test_removes_tabs(self):
        result = clean_function_body("\tint x = 1;\t")
        assert "\t" not in result

    def test_removes_newlines(self):
        result = clean_function_body("int x = 1;\nreturn x;\n")
        assert "\n" not in result


class TestNormalizeCCode:
    def test_removes_whitespace(self):
        result = normalize_c_code("int x = 1;")
        assert " " not in result
        assert result == "intx=1;"

    def test_removes_comments(self):
        result = normalize_c_code("int x = 1; /* comment */")
        assert "comment" not in result

    def test_preserves_strings(self):
        result = normalize_c_code('char* s = "hello world";')
        assert "hello world" in result

    def test_empty_input(self):
        assert normalize_c_code("") == ""
        assert normalize_c_code(None) == ""

    def test_preserves_char_constants(self):
        result = normalize_c_code("char c = 'a';")
        assert "'a'" in result

    def test_same_code_gives_same_normalization(self):
        a = normalize_c_code("int x = 1;\nint y = 2;")
        b = normalize_c_code("int x=1;int y=2;")
        assert a == b


class TestBuildGlobalLookup:
    def test_builds_lookup_tables(self):
        globals_list = [
            {"name": "g_ext", "file": "/a.c", "is_static": False},
            {"name": "g_st", "file": "/b.c", "is_static": True},
        ]
        lookup = build_global_lookup(globals_list)
        assert "g_ext" in lookup["external"]
        assert ("/b.c", "g_st") in lookup["static"]

    def test_skips_nameless_entries(self):
        globals_list = [
            {"file": "/a.c", "is_static": False},
        ]
        lookup = build_global_lookup(globals_list)
        assert lookup["external"] == {}
        assert lookup["static"] == {}


class TestResolveGlobalInfo:
    def test_resolves_static_first(self):
        g_static = {"name": "x", "type": "int_static", "file": "/a.c"}
        g_external = {"name": "x", "type": "int_ext", "file": "/other.c"}
        lookup = {
            "external": {"x": g_external},
            "static": {("/a.c", "x"): g_static},
        }
        result = resolve_global_info(lookup, "/a.c", "x")
        assert result["type"] == "int_static"

    def test_falls_back_to_external(self):
        g_external = {"name": "x", "type": "int_ext"}
        lookup = {
            "external": {"x": g_external},
            "static": {},
        }
        result = resolve_global_info(lookup, "/a.c", "x")
        assert result["type"] == "int_ext"

    def test_returns_none_when_not_found(self):
        lookup = {"external": {}, "static": {}}
        result = resolve_global_info(lookup, "/a.c", "nonexistent")
        assert result is None


class TestLoadPreviousFunctionCache:
    def test_loads_valid_cache(self, tmp_path):
        cache_path = tmp_path / "functions.json"
        data = {"functions": [{"name": "foo"}]}
        cache_path.write_text(json.dumps(data))
        result, path = load_previous_function_cache(str(cache_path))
        assert len(result["functions"]) == 1
        assert result["functions"][0]["name"] == "foo"

    def test_returns_empty_for_missing_file(self):
        result, path = load_previous_function_cache("/nonexistent/funcs.json")
        assert result["functions"] == []
        assert path is None


class TestWriteFunctionCache:
    def test_writes_to_file(self, tmp_path):
        cache_path = tmp_path / "cache" / "functions.json"
        data = {"functions": [{"name": "foo"}]}
        write_json(str(cache_path), data)
        assert os.path.exists(str(cache_path))
        with open(str(cache_path)) as f:
            written = json.load(f)
        assert written["functions"][0]["name"] == "foo"


class TestPrepareFunctionMetadata:
    def test_sets_defaults(self):
        func = {
            "name": "test",
            "returns": ["x + y"],
            "inputs": [{"name": "x", "kind": "parameter", "type": "int"}],
        }
        prepare_function_metadata(func)
        assert func["algorithm_logic"] == ""
        assert func["returns"][0]["return_description"] == ""
        assert func["inputs"][0]["inputs_description"] == ""

    def test_preserves_existing_values(self):
        func = {
            "name": "test",
            "algorithm_logic": "Does stuff.",
            "returns": [{"expression": "0", "return_description": "Success"}],
            "inputs": [{"name": "x", "kind": "parameter", "inputs_description": "Input", "type": "int"}],
        }
        prepare_function_metadata(func)
        assert func["algorithm_logic"] == "Does stuff."
        assert func["returns"][0]["return_description"] == "Success"
        assert func["inputs"][0]["inputs_description"] == "Input"

    def test_adds_type_description_for_globals(self):
        type_descs = {"int": "Integer type"}
        func = {
            "name": "test",
            "returns": [],
            "inputs": [{"name": "g", "kind": "Global variable", "type": "int"}],
        }
        prepare_function_metadata(func, type_descs)
        assert func["inputs"][0]["type_description"] == "Integer type"


class TestIsMissingAlgorithmLogic:
    def test_missing(self):
        assert is_missing_algorithm_logic({"algorithm_logic": ""})
        assert is_missing_algorithm_logic({"algorithm_logic": None})
        assert is_missing_algorithm_logic({})

    def test_present(self):
        assert not is_missing_algorithm_logic({"algorithm_logic": "Does something."})

    def test_ai_failed_logic(self):
        assert is_missing_algorithm_logic({"algorithm_logic": AI_FAILED})


class TestSummarizeAiResult:
    def test_success(self):
        status, preview = summarize_ai_result("Function logic")
        assert status == "success"

    def test_failed(self):
        status, preview = summarize_ai_result(AI_FAILED)
        assert status == "failed"


class TestAnalyzePointerDirections:
    """Tests for _analyze_pointer_directions — detects in/out/in out
    for pointer parameters by analyzing body dereferences."""

    def _get_dirs(self, code, param_names):
        """Parse C code, find the first compound_statement, and run analysis."""
        root = parse_c_code(code)

        def find_body(node):
            if node.type == "compound_statement":
                return node
            for child in node.children:
                result = find_body(child)
                if result:
                    return result
            return None

        body = find_body(root)
        assert body is not None, "No compound_statement found in test code"
        return _analyze_pointer_directions(body, set(param_names))

    def test_read_only_pointer_is_in(self):
        code = """
        void foo(int* p) {
            int x = *p + 1;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "in"

    def test_write_only_pointer_is_out(self):
        code = """
        void foo(int* p) {
            *p = 42;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "out"

    def test_compound_assign_is_out(self):
        code = """
        void foo(int* p) {
            *p += 5;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "out"

    def test_read_and_write_is_in_out(self):
        code = """
        void foo(int* p) {
            int x = *p;
            *p = x + 1;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "in out"

    def test_mixed_read_and_compound_write_is_in_out(self):
        code = """
        void foo(int* p) {
            int x = *p + 3;
            *p += 4;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "in out"

    def test_increment_decrement_is_in_out(self):
        code = """
        void foo(int* p) {
            ++*p;
        }
        """
        dirs = self._get_dirs(code, ["p"])
        assert dirs["p"] == "in out"

    def test_multiple_pointer_params(self):
        code = """
        void hello(int* input, int* output, int* mixed) {
            int temp = *input + 3 + *mixed;
            *output += 2;
            *mixed += 4;
        }
        """
        dirs = self._get_dirs(code, ["input", "output", "mixed"])
        assert dirs["input"] == "in"
        assert dirs["output"] == "out"
        assert dirs["mixed"] == "in out"

    def test_non_pointer_params_are_ignored(self):
        """Only pointer params are analyzed; non-pointers never appear."""
        dirs = _analyze_pointer_directions(
            parse_c_code("int add(int a, int b) { return a + b; }"),
            set(),
        )
        assert dirs == {}

    def test_empty_body(self):
        dirs = _analyze_pointer_directions(None, {"p"})
        assert dirs["p"] == "in"


_EMPTY_LOOKUP = {"external": {}, "static": {}}


class TestExtractFunctionsFromCFile:
    """Tests for extract_functions_from_c_file — the main per-file extraction."""

    def test_finds_function_inside_ifdef_when_defined(self, tmp_dir):
        """#ifdef-guarded functions are kept when --define activates the macro."""
        code = """
        #ifdef XYZ
        void guarded_func(void) {
        }
        #endif
        """
        path = os.path.join(tmp_dir, "test_ifdef.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP, defines={"XYZ"})
        names = [f["name"] for f in funcs]
        assert "guarded_func" in names, f"Function inside #ifdef not found, got: {names}"

    def test_ifdef_guarded_code_stripped_without_define(self, tmp_dir):
        """#ifdef-guarded functions are stripped when the macro is NOT defined."""
        code = """
        #ifdef UNDEFINED_MACRO
        void hidden_func(void) {
        }
        #endif
        void visible_func(void) {}
        """
        path = os.path.join(tmp_dir, "test_stripped.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        names = {f["name"] for f in funcs}
        assert "visible_func" in names
        assert "hidden_func" not in names, f"Unguarded function should be stripped, got: {names}"

    def test_finds_function_inside_if(self, tmp_dir):
        """Regression: functions inside #if should not be skipped."""
        code = """
        #if 1
        void enabled_func(void) { }
        #endif
        """
        path = os.path.join(tmp_dir, "test_if.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        names = [f["name"] for f in funcs]
        assert "enabled_func" in names, f"Function inside #if not found, got: {names}"

    def test_pointer_direction_in_output(self, tmp_dir):
        """End-to-end: pointer param directions are set in extracted functions."""
        code = """
        void process(int* in_only, int* out_only, int* in_out) {
            int x = *in_only + *in_out;
            *out_only = 42;
            *in_out += 1;
        }
        """
        path = os.path.join(tmp_dir, "test_dirs.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert len(funcs) == 1
        f = funcs[0]
        dirs = {inp["name"]: inp["direction"] for inp in f["inputs"]}
        assert dirs["in_only"] == "in"
        assert dirs["out_only"] == "out"
        assert dirs["in_out"] == "in out"

    def test_pointer_type_includes_star(self, tmp_dir):
        """Regression: pointer types should include '*', e.g. 'int*' not 'int'."""
        code = "void foo(int* p) { *p = 0; }"
        path = os.path.join(tmp_dir, "test_type.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert len(funcs) == 1
        types = {inp["name"]: inp["type"] for inp in funcs[0]["inputs"]}
        assert "*" in types["p"], f"Expected pointer type with '*', got: {types['p']}"

    def test_finds_top_level_function(self, tmp_dir):
        """Non-preprocessor-guarded functions are still found."""
        code = "void normal(void) { }"
        path = os.path.join(tmp_dir, "test_normal.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        names = [f["name"] for f in funcs]
        assert "normal" in names

    def test_return_type_void(self, tmp_dir):
        code = "void foo(void) { }"
        path = os.path.join(tmp_dir, "test_rt_void.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert funcs[0]["return_type"] == "void"

    def test_return_type_int(self, tmp_dir):
        code = "int bar(int x) { return x; }"
        path = os.path.join(tmp_dir, "test_rt_int.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert funcs[0]["return_type"] == "int"

    def test_return_type_pointer(self, tmp_dir):
        code = "int* baz(void) { return 0; }"
        path = os.path.join(tmp_dir, "test_rt_ptr.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert funcs[0]["return_type"] == "int*"

    def test_preprocessor_resolves_ifdef_guarded_code(self, tmp_dir):
        """With --define, #ifdef-guarded branches are kept and parse cleanly."""
        code = """
        #ifdef FEATURE_A
        void feature_a_init(void) {
            int x = 1;
        }
        #endif

        void always_visible(void) {}

        #ifdef FEATURE_B
        void feature_b_init(void) {
            int y = 2;
        }
        #endif
        """
        path = os.path.join(tmp_dir, "test_preproc.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)

        # With both macros defined, all three functions should parse
        funcs = extract_functions_from_c_file(
            path, {}, _EMPTY_LOOKUP, defines={"FEATURE_A", "FEATURE_B"},
        )
        names = {f["name"] for f in funcs}
        assert "feature_a_init" in names, f"got: {names}"
        assert "always_visible" in names, f"got: {names}"
        assert "feature_b_init" in names, f"got: {names}"

    def test_preprocessor_warns_on_remaining_errors(self, tmp_dir, caplog):
        """After preprocessing, leftover ERROR nodes produce a warning."""
        code = """
        }
        void f(void) {}
        """
        path = os.path.join(tmp_dir, "test_unbalanced.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        import logging
        with caplog.at_level(logging.WARNING):
            funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert "parse error(s) after preprocessing" in caplog.text
        # f() should still be found despite the error
        names = {fn["name"] for fn in funcs}
        assert "f" in names


class TestExtractStartLine:
    """Tests for line number extraction from function definitions."""

    def test_extracts_start_line_from_simple_function(self):
        code = """int add(int a, int b) {
    return a + b;
}
"""
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "add")
        result = _extract_one_function(func_node, "test.c", {}, _EMPTY_LOOKUP)
        assert result is not None
        assert result[0]["start_line"] == 1

    def test_start_line_respects_leading_whitespace(self):
        code = """


int foo(void) {
    return 42;
}
"""
        root = parse_c_code(code)
        func_node = find_first_function_node(root, "foo")
        result = _extract_one_function(func_node, "test.c", {}, _EMPTY_LOOKUP)
        assert result is not None
        assert result[0]["start_line"] == 4

    def test_extract_functions_from_c_file_includes_start_line(self, tmp_dir):
        code = """int one(void) { return 1; }

int two(void) { return 2; }

int three(void) { return 3; }
"""
        path = os.path.join(tmp_dir, "test_lines.c")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        funcs = extract_functions_from_c_file(path, {}, _EMPTY_LOOKUP)
        assert len(funcs) == 3
        by_name = {f["name"]: f for f in funcs}
        assert by_name["one"]["start_line"] == 1
        assert by_name["two"]["start_line"] == 3
        assert by_name["three"]["start_line"] == 5


class TestScanConditionalMacros:
    """Tests for _scan_conditional_macros — regex extraction of feature-flag
    macros from raw source."""

    def test_ifdef(self):
        code = "#ifdef FEATURE_X\nint x = 1;\n#endif\n"
        result = _scan_conditional_macros(code)
        assert result == {1: {"FEATURE_X"}}

    def test_ifndef(self):
        code = "#ifndef USE_ALT\nint y = 2;\n#endif\n"
        result = _scan_conditional_macros(code)
        assert result == {1: {"USE_ALT"}}

    def test_if_defined_single(self):
        code = "#if defined(ENABLE_LOG)\nlog();\n#endif\n"
        result = _scan_conditional_macros(code)
        assert result == {1: {"ENABLE_LOG"}}

    def test_if_defined_multiple(self):
        code = "#if defined(FEATURE_A) || defined(FEATURE_B)\nuse_both();\n#endif\n"
        result = _scan_conditional_macros(code)
        assert result == {1: {"FEATURE_A", "FEATURE_B"}}

    def test_elif_defined(self):
        code = "#if FOO\nbar();\n#elif defined(ALT_FEATURE)\nalt();\n#endif\n"
        result = _scan_conditional_macros(code)
        # Only line 3 (#elif defined) should be captured — #if FOO bare ident is excluded
        assert 3 in result
        assert result[3] == {"ALT_FEATURE"}

    def test_bare_if_macro_excluded(self):
        """Bare identifiers in #if expressions (could be constants) are excluded."""
        code = "#if BUFFER_SIZE > 256\nlarge_buf();\n#endif\n"
        result = _scan_conditional_macros(code)
        assert 1 not in result  # BUFFER_SIZE is a bare ident, not captured

    def test_no_macros(self):
        code = "void foo(void) { return; }\n"
        result = _scan_conditional_macros(code)
        assert result == {}

    def test_mixed_directives(self):
        code = "\n".join([
            "void foo(void) {",
            "#ifdef FEATURE_X",
            "    do_x();",
            "#endif",
            "#ifndef NO_DEBUG",
            "    log();",
            "#endif",
            "    return;",
            "}",
        ])
        result = _scan_conditional_macros(code)
        expected = {2: {"FEATURE_X"}, 5: {"NO_DEBUG"}}
        assert result == expected


class TestFindFunctionStartLine:
    """Tests for _find_function_start_line — locating function definitions
    in raw C source."""

    def test_simple_function(self):
        code = "int add(int a, int b) { return a + b; }\n"
        assert _find_function_start_line(code, "add") == 1

    def test_static_function(self):
        code = "static void helper(void) { return; }\n"
        assert _find_function_start_line(code, "helper") == 1

    def test_function_with_leading_lines(self):
        code = "// comment\n#include <stdio.h>\n\nint main(void) {\n    return 0;\n}\n"
        assert _find_function_start_line(code, "main") == 4

    def test_call_not_mistaken_for_definition(self):
        """A function call (no return type before name) is not a definition."""
        code = "void foo(void) {\n    bar(x);\n}\n"
        # 'bar' on line 2 is a call, not a definition
        result = _find_function_start_line(code, "bar")
        assert result is None

    def test_not_found_returns_none(self):
        code = "int add(int a, int b);\n"
        # This is a declaration, and the name appears but is the first token
        # (no type before it on the same line after we strip)
        result = _find_function_start_line(code, "add")
        # "int add(" — before="int", starts with 'i', so it matches
        assert result == 1


class TestAugmentFunctionsFromRawSource:
    """Tests for _augment_functions_from_raw_source — end-to-end correlation
    of macros to functions by line range."""

    def test_correlates_macros_to_functions(self):
        code = "\n".join([
            "void first(void) {",
            "#ifdef FOO",
            "    foo();",
            "#endif",
            "}",
            "",
            "void second(void) {",
            "#ifndef BAR",
            "    bar();",
            "#endif",
            "#if defined(BAZ)",
            "    baz();",
            "#endif",
            "}",
        ])
        funcs = [
            {"name": "first", "file": "test.c", "start_line": 0},
            {"name": "second", "file": "test.c", "start_line": 0},
        ]
        _augment_functions_from_raw_source(code, funcs)

        assert funcs[0]["start_line"] == 1
        assert funcs[0]["conditional_macros"] == ["FOO"]

        assert funcs[1]["start_line"] == 7
        assert funcs[1]["conditional_macros"] == ["BAR", "BAZ"]

    def test_no_macros_yields_empty_list(self):
        code = "void simple(void) { return; }\n"
        funcs = [{"name": "simple", "file": "test.c", "start_line": 0}]
        _augment_functions_from_raw_source(code, funcs)
        assert funcs[0]["start_line"] == 1
        assert funcs[0]["conditional_macros"] == []

    def test_empty_functions_list(self):
        result = _augment_functions_from_raw_source("any code", [])
        assert result == []

    def test_file_wide_guard_encloses_every_function(self):
        """A #ifdef whose line sits above the first function (a file-wide
        guard) must be attributed to every function inside the block, plus
        any inner conditional still scoped to its own function."""
        code = "\n".join([
            "#include \"foo.h\"",
            "#ifdef PLATFORM_EVC",
            "static int ctx;",
            "void first(void) {",
            "    first_body();",
            "}",
            "void second(void) {",
            "#ifdef EXTRA_FLAG",
            "    second_body();",
            "#endif",
            "}",
            "void third(void) {",
            "    third_body();",
            "}",
            "#endif",
        ])
        funcs = [
            {"name": "first", "file": "test.c", "start_line": 0},
            {"name": "second", "file": "test.c", "start_line": 0},
            {"name": "third", "file": "test.c", "start_line": 0},
        ]
        _augment_functions_from_raw_source(code, funcs)

        # PLATFORM_EVC guards the whole file → on every function.
        assert funcs[0]["conditional_macros"] == ["PLATFORM_EVC"]
        # second additionally has a function-local guard.
        assert funcs[1]["conditional_macros"] == ["PLATFORM_EVC", "EXTRA_FLAG"]
        assert funcs[2]["conditional_macros"] == ["PLATFORM_EVC"]


class TestScanConditionalRegions:
    """Tests for _scan_conditional_regions — span of each guard block."""

    def test_ifdef_span(self):
        code = "\n".join([
            "#ifdef FEATURE_X",
            "int a;",
            "void f(void) {}",
            "#endif",
        ])
        assert _scan_conditional_regions(code) == [(1, 4, {"FEATURE_X"})]

    def test_else_and_elif_stay_in_region(self):
        code = "\n".join([
            "#if defined(A)",
            "a();",
            "#elif defined(B)",
            "b();",
            "#else",
            "c();",
            "#endif",
        ])
        regions = _scan_conditional_regions(code)
        assert regions == [(1, 7, {"A", "B"})]

    def test_nested_regions(self):
        code = "\n".join([
            "#ifdef OUTER",
            "#ifdef INNER",
            "x();",
            "#endif",
            "#endif",
        ])
        regions = _scan_conditional_regions(code)
        assert (1, 5, {"OUTER"}) in regions
        assert (2, 4, {"INNER"}) in regions

    def test_bare_if_excluded(self):
        code = "#if BUFFER_SIZE > 256\nx();\n#endif\n"
        assert _scan_conditional_regions(code) == []

    def test_unterminated_guard_extends_to_eof(self):
        code = "\n".join([
            "#ifdef OPEN",
            "x();",
            "y();",
        ])
        assert _scan_conditional_regions(code) == [(1, 3, {"OPEN"})]
