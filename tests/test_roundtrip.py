"""Tests for the GGUF round-trip comparison.

Written around the failures that matter: a converter that drops the chat
template, renumbers EOS, or turns this model's <tool_call><function=...> shape
into the common JSON shape. Each of those produces a valid GGUF file, which is
exactly why "a GGUF exists" is not the verdict.
"""

import unittest

from lab import roundtrip as rt


def side(**kw):
    base = {
        "tokenizer": {"vocab_size": 248320, "eos_token_id": 248046,
                      "bos_token_id": None, "pad_token_id": 248044,
                      "probe_ids": {"hello": [1, 2, 3]}},
        "chat_template": "{{- 'x' -}}",
        "rendered": {"plain": "<|im_start|>user\nhi<|im_end|>"},
        "generations": {"plain": "the answer is 4"},
        "tool_call_shape": "function_xml",
    }
    base.update(kw)
    return base


class ToolCallShape(unittest.TestCase):
    def test_this_models_own_format_is_recognised(self):
        self.assertEqual(
            rt.tool_call_shape("<tool_call><function=read_file>path</function></tool_call>"),
            "function_xml")

    def test_the_common_qwen_json_shape_is_distinguished(self):
        self.assertEqual(rt.tool_call_shape('<tool_call>{"name": "read_file"}</tool_call>'),
                         "json")

    def test_a_marker_in_an_unknown_form_is_not_reported_as_absent(self):
        """'unparsed' and 'none' are different failures and must not merge."""
        self.assertEqual(rt.tool_call_shape("<tool_call>read_file(path)</tool_call>"),
                         "unparsed")

    def test_no_call_is_none(self):
        self.assertEqual(rt.tool_call_shape("just prose"), "none")
        self.assertEqual(rt.tool_call_shape(""), "none")


class ToolCallDetail(unittest.TestCase):
    """The real generation nests arguments as <parameter=NAME>value</parameter>.

    That was measured from the loaded model, not read off the template, which
    only revealed that <function=...> was used. A conversion could keep the
    function wrapper and lose the parameter nesting, and a shape-only check
    would pass while nothing downstream could parse the call.
    """

    OBSERVED = ("<think></think><tool_call><function=read_file>"
                "<parameter=path>/tmp/a.txt</parameter></function></tool_call><|im_end|>")

    def test_the_observed_generation_is_fully_described(self):
        d = rt.tool_call_detail(self.OBSERVED)
        self.assertEqual(d["shape"], "function_xml")
        self.assertEqual(d["function_name"], "read_file")
        self.assertEqual(d["argument_style"], "parameter_tags")
        self.assertEqual(d["argument_names"], ["path"])

    def test_losing_parameter_nesting_is_visible(self):
        d = rt.tool_call_detail("<tool_call><function=read_file>/tmp/a.txt</function></tool_call>")
        self.assertEqual(d["shape"], "function_xml")
        self.assertIsNone(d["argument_style"])
        self.assertEqual(d["argument_names"], [])

    def test_a_json_argument_style_is_distinguished(self):
        d = rt.tool_call_detail('<tool_call>{"name":"read_file","arguments":{"path":"/a"}}</tool_call>')
        self.assertEqual(d["argument_style"], "json_object")

    def test_no_call_yields_no_detail(self):
        d = rt.tool_call_detail("just prose")
        self.assertEqual(d["shape"], "none")
        self.assertIsNone(d["function_name"])


class Comparison(unittest.TestCase):
    def test_identical_sides_pass(self):
        r = rt.compare(side(), side())
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["failed"], [])

    def test_a_dropped_chat_template_fails(self):
        r = rt.compare(side(), side(chat_template=None))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("chat_template.exact", r["failed"])

    def test_a_renumbered_eos_fails(self):
        after = side()
        after["tokenizer"] = dict(after["tokenizer"], eos_token_id=2)
        r = rt.compare(side(), after)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("tokenizer.eos_token_id", r["failed"])

    def test_a_changed_vocab_size_fails(self):
        after = side()
        after["tokenizer"] = dict(after["tokenizer"], vocab_size=151936)
        r = rt.compare(side(), after)
        self.assertIn("tokenizer.vocab_size", r["failed"])

    def test_losing_the_tool_call_format_fails_and_says_so(self):
        r = rt.compare(side(), side(tool_call_shape="json"))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("tool_call.shape", r["failed"])
        note = next(c["note"] for c in r["checks"] if c["check"] == "tool_call.shape")
        self.assertIn("<function=", note)

    def test_a_differing_generation_fails_at_zero_tolerance(self):
        r = rt.compare(side(), side(generations={"plain": "the answer is 5"}))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("generation[plain]", r["failed"])

    def test_tolerance_is_recorded_and_can_absorb_a_small_difference(self):
        a = side(generations={"plain": "the answer is 4" + "." * 200})
        b = side(generations={"plain": "the answer is 4" + "." * 199 + "!"})
        r = rt.compare(a, b, generation_tolerance=0.05)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["generation_tolerance"], 0.05)

    def test_zero_tolerance_is_the_default(self):
        r = rt.compare(side(), side())
        self.assertEqual(r["generation_tolerance"], 0.0)

    def test_a_missing_generation_is_a_failure_not_a_match(self):
        r = rt.compare(side(), side(generations={}))
        self.assertEqual(r["verdict"], "FAIL")
        note = next(c["note"] for c in r["checks"] if c["check"] == "generation[plain]")
        self.assertIn("one side produced nothing", note)

    def test_token_counts_are_compared_when_the_gguf_side_lacks_ids(self):
        after = side()
        after["tokenizer"] = {k: v for k, v in after["tokenizer"].items() if k != "probe_ids"}
        after["tokenizer"]["probe_counts"] = {"hello": 3}
        r = rt.compare(side(), after)
        self.assertEqual(r["verdict"], "PASS")
        self.assertTrue(any(c["check"] == "tokenizer.count[hello]" for c in r["checks"]))

    def test_a_token_count_mismatch_fails(self):
        after = side()
        after["tokenizer"] = {k: v for k, v in after["tokenizer"].items() if k != "probe_ids"}
        after["tokenizer"]["probe_counts"] = {"hello": 5}
        r = rt.compare(side(), after)
        self.assertEqual(r["verdict"], "FAIL")

    def test_there_is_no_partial_credit(self):
        """One difference is FAIL, never PARTIAL: each of these changes answers."""
        r = rt.compare(side(), side(generations={"plain": "different"}))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertNotEqual(r["verdict"], "PARTIAL")
        self.assertIn("/", r["summary"])


if __name__ == "__main__":
    unittest.main()
