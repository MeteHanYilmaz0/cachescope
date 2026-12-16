import json
from pathlib import Path
import subprocess
import sys
import unittest

from cachescope import simulate


CLI = Path(__file__).resolve().parents[1]/"cachescope.py"
TRACE = [[1,2,7,8,90],[1,2,9,10,91],[3,4,7,8,92],[1,2,7,8,90]]


class CacheMechanicsTest(unittest.TestCase):
    def test_zero_capacity_repeats_without_admission_or_eviction(self):
        report=simulate([[1,2,3],[1,2,3]],block_size=2,capacity=0)
        self.assertEqual(len(report["requests"]),2)
        a,b=report["requests"]
        self.assertEqual(
            [(r["reused_tokens"],r["fresh_full_tokens"],r["repeated_full_tokens"],r["uncached_tail_tokens"]) for r in (a,b)],
            [(0,2,0,1),(0,0,2,1)],
        )
        for r in (a,b):
            self.assertEqual(r["computed_tokens"],3)
            self.assertEqual(r["evicted_blocks"],[])
            self.assertEqual(r["kept_lru"],[])

    def test_boundary_partial_tail_and_empty_request(self):
        rows=simulate([[1,2],[1,2,3],[1,2,3],[1,2,3,4],[]],block_size=2,capacity=8)["requests"]
        self.assertEqual([r["reused_tokens"] for r in rows],[0,2,2,2,0])
        self.assertEqual([r["uncached_tail_tokens"] for r in rows],[0,1,1,0,0])
        self.assertEqual([r["fresh_full_tokens"] for r in rows],[2,0,0,2,0])
        self.assertEqual(rows[2]["kept_lru"],["B1"])
        self.assertEqual(rows[4]["computed_tokens"],0)

    def test_collision_with_same_suffix_and_immediate_previous_block_is_not_reuse(self):
        rep=simulate([[1,2,3,4,5,6],[9,9,3,4,5,6],[1,2,3,4,5,6]],block_size=2,capacity=20)
        self.assertEqual([r["reused_tokens"] for r in rep["requests"]],[0,0,6])
        self.assertEqual([r["fresh_full_tokens"] for r in rep["requests"]],[6,6,0])
        leaf_a,leaf_b=rep["blocks"][2],rep["blocks"][5]
        self.assertEqual(leaf_a["tokens"],leaf_b["tokens"])
        self.assertNotEqual(leaf_a["parent"],leaf_b["parent"])

    def test_hit_refreshes_lru_and_evicted_request_is_recomputed(self):
        rows=simulate([[1,2],[3,4],[1,2],[5,6],[1,2],[3,4]],block_size=2,capacity=2)["requests"]
        self.assertEqual(rows[2]["kept_lru"],["B2","B1"])
        self.assertEqual(rows[3]["evicted_blocks"],["B2"])
        self.assertEqual(rows[4]["reused_tokens"],2)
        self.assertEqual(rows[5]["repeated_full_tokens"],2)
        self.assertEqual(rows[5]["evicted_blocks"],["B3"])
        self.assertEqual(rows[5]["kept_lru"],["B1","B2"])

    def test_immediate_admission_can_evict_later_block_in_same_request(self):
        report=simulate([[1,2,3,4],[1,2,3,4]],block_size=2,capacity=1)
        second=report["requests"][1]
        self.assertEqual(second["reused_tokens"],0)
        self.assertEqual(second["repeated_full_tokens"],4)
        self.assertEqual(second["evicted_blocks"],["B2","B1"])
        self.assertEqual(second["kept_lru"],["B2"])

    def test_demo_capacities_show_same_trace_less_recomputation_with_large_cache(self):
        small=simulate(TRACE,block_size=2,capacity=2)
        large=simulate(TRACE,block_size=2,capacity=6)
        self.assertEqual(small["blocks"],large["blocks"])
        self.assertEqual([r["reused_tokens"] for r in small["requests"]],[0,2,0,0])
        self.assertEqual([r["reused_tokens"] for r in large["requests"]],[0,2,0,4])
        self.assertEqual([small["totals"]["computed_tokens"],large["totals"]["computed_tokens"]],[18,14])
        self.assertEqual(small["requests"][-1]["repeated_full_tokens"],4)
        self.assertEqual(large["requests"][-1]["repeated_full_tokens"],0)
        for report in (small,large):
            for row in report["requests"]:
                self.assertEqual(row["reused_tokens"]+row["computed_tokens"],row["input_tokens"])
                self.assertEqual(row["computed_tokens"],sum(row[k] for k in
                    ("fresh_full_tokens","repeated_full_tokens","uncached_tail_tokens")))
                self.assertLessEqual(len(row["kept_lru"]),report["capacity_blocks"])

    def test_empty_trace_and_explicit_input_bounds(self):
        result=simulate([],block_size=512,capacity=2048)
        self.assertEqual(result["requests"],[])
        self.assertEqual(result["totals"]["input_tokens"],0)
        with self.assertRaisesRegex(ValueError,"at most 512"):
            simulate([[1]*513],block_size=2,capacity=1)
        with self.assertRaisesRegex(ValueError,"16384"):
            simulate([[1]*512]*33,block_size=2,capacity=1)
        with self.assertRaisesRegex(ValueError,"at most 256"):
            simulate([[]]*257,block_size=2,capacity=1)

    def test_bad_size_shapes_and_ids_rejected(self):
        for k in (True,0,513,2.0):
            with self.subTest(k=k),self.assertRaises(ValueError):
                simulate([[1,2]],block_size=k,capacity=1)
        for c in (True,-1,2049,2.0):
            with self.subTest(c=c),self.assertRaises(ValueError):
                simulate([[1,2]],block_size=2,capacity=c)
        for trace in ([1,2],[[True]],[[2.0]],[[-1]],[[2**31]],"not a trace"):
            with self.subTest(trace=trace),self.assertRaises(ValueError):
                simulate(trace,block_size=2,capacity=1)


class CliTest(unittest.TestCase):
    def invoke(self,*argv,text=None):
        return subprocess.run([sys.executable,"-I","-B",str(CLI),*argv],input=text,
                              text=True,capture_output=True,timeout=5)

    def test_demo_json_is_deterministic_and_showcases_both_capacities(self):
        a=self.invoke("demo","--json")
        b=self.invoke("demo","--json")
        self.assertEqual(a.returncode,0,a.stderr)
        self.assertEqual(a.stdout,b.stdout)
        reports=json.loads(a.stdout)["runs"]
        self.assertEqual([r["capacity_blocks"] for r in reports],[2,6])
        self.assertEqual([r["totals"]["reused_tokens"] for r in reports],[2,6])

    def test_trace_stdin_and_invalid_payload(self):
        good=self.invoke("trace","-","--block-size","2","--capacity","2","--json",text="[[0,1],[0,1,2]]")
        self.assertEqual(good.returncode,0,good.stderr)
        self.assertEqual(json.loads(good.stdout)["requests"][1]["reused_tokens"],2)
        bad=self.invoke("trace","-","--block-size","2","--capacity","2","--json",text="[[true]]")
        self.assertEqual(bad.returncode,2)
        self.assertEqual(bad.stdout,"")
        self.assertIn("integer token ID",bad.stderr)
