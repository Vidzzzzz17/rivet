"""Independent affine-IR certificates: positive and fail-closed checks."""
from copy import deepcopy
import io
import itertools
import json
from unittest import mock
import unittest

from rivet import proof_certificate as proof


def example():
    return {
        "schema": proof.IR_SCHEMA,
        "inputs": {"slot": [0, 31], "offset": [-2, 2]},
        "steps": [
            {"name": "twice", "op": "mul", "left": 2, "right": "slot"},
            {"name": "base", "op": "add", "left": "twice", "right": 1},
            {"name": "shifted", "op": "add", "left": "base", "right": "offset"},
            {"name": "unshifted", "op": "sub", "left": "shifted", "right": "offset"},
        ],
        "return": "unshifted",
        "ensures": [
            {"op": "ge", "left": "result", "right": 1},
            {"op": "le", "left": "result", "right": 63},
            {"op": "eq", "left": "result", "right": "base"},
        ],
    }


class CertificateTests(unittest.TestCase):
    def test_affine_correlation_and_all_steps(self):
        program = example()
        cert = proof.prove(program)
        self.assertTrue(proof.check(program, cert))
        self.assertEqual(cert["return"], {"lower": 1, "upper": 63})
        self.assertEqual(cert["steps"][2], {"name": "shifted", "lower": -1, "upper": 65})
        self.assertEqual(cert["ensures"][2], {"index": 2, "op": "eq", "lower": 0, "upper": 0})
        # Exhaustive concrete execution is a test of the checker, not the
        # proof algorithm. The certificate itself uses exact affine forms.
        observations = [[] for _ in program["steps"]]
        for slot, offset in itertools.product(range(32), range(-2, 3)):
            values = [slot * 2, slot * 2 + 1, slot * 2 + 1 + offset, slot * 2 + 1]
            for obs, value in zip(observations, values):
                obs.append(value)
        for obs, claim in zip(observations, cert["steps"]):
            self.assertEqual((min(obs), max(obs)), (claim["lower"], claim["upper"]))

    def test_overflow_before_cancellation_is_not_proved(self):
        program = example()
        program["inputs"]["slot"] = [0, proof.MAX_I64]
        with self.assertRaisesRegex(proof.ProofError, "step twice: i64 overflow"):
            proof.prove(program)

    def test_negative_and_boundary_arithmetic(self):
        program = {"schema": proof.IR_SCHEMA, "inputs": {"x": [proof.MIN_I64, -1]},
                   "steps": [{"name": "neg", "op": "mul", "left": "x", "right": -1}],
                   "return": "neg", "ensures": [{"op": "ge", "left": "result", "right": 0}]}
        with self.assertRaisesRegex(proof.ProofError, "overflow"):
            proof.prove(program)
        program["inputs"]["x"] = [proof.MIN_I64 + 1, -1]
        self.assertEqual(proof.prove(program)["return"], {"lower": 1, "upper": proof.MAX_I64})

    def test_proof_only_difference_can_exceed_i64(self):
        program = {"schema": proof.IR_SCHEMA, "inputs": {}, "steps": [],
                   "return": proof.MAX_I64,
                   "ensures": [{"op": "gt", "left": "result", "right": proof.MIN_I64}]}
        self.assertEqual(proof.prove(program)["ensures"][0]["upper"], (1 << 64) - 1)

    def test_wrong_contract_rejected(self):
        program = example()
        program["ensures"][1]["right"] = 62
        with self.assertRaisesRegex(proof.ProofError, "postcondition 1"):
            proof.prove(program)
        with self.assertRaises(proof.ProofError):
            proof.check(program, proof.prove(example()))

    def test_certificate_and_digest_tampering(self):
        program = example()
        cert = proof.prove(program)
        for mutate in (
            lambda c: c["steps"][0].update(lower=-1),
            lambda c: c["ensures"][0].update(index=True),
            lambda c: c["return"].update(lower=True),
            lambda c: c["steps"].pop(),
            lambda c: c.update(program_sha256="0" * 64),
            lambda c: c.update(extra=1),
            lambda c: c["return"].update(upper=63.0),
        ):
            forged = deepcopy(cert)
            mutate(forged)
            with self.subTest(forged=forged), self.assertRaisesRegex(proof.ProofError, "mismatch"):
                proof.check(program, forged)
        changed = deepcopy(program)
        changed["inputs"]["offset"] = [-3, 3]
        with self.assertRaisesRegex(proof.ProofError, "mismatch"):
            proof.check(changed, cert)
        reversed_keys = dict(reversed(list(program.items())))
        self.assertTrue(proof.check(reversed_keys, cert))

    def test_fail_closed_syntax_and_limits(self):
        for mutate in (
            lambda p: p.update(extra=1),
            lambda p: p.update(schema="unknown"),
            lambda p: p["inputs"].update(result=[0, 1]),
            lambda p: p["inputs"].update(offset=[2, 1]),
            lambda p: p["inputs"].update(offset=[False, 1]),
            lambda p: p["steps"][0].update(left="missing"),
            lambda p: p["steps"][0].update(right="twice"),
            lambda p: p["steps"][0].update(name="slot"),
            lambda p: p["steps"][0].update(left="offset"),
            lambda p: p["steps"][0].update(op="div"),
            lambda p: p.update(ensures=[]),
            lambda p: p.update(steps=p["steps"] * 40),
        ):
            program = example()
            mutate(program)
            with self.subTest(program=program), self.assertRaises(proof.ProofError):
                proof.prove(program)

    def test_ne_is_conservative_not_sampling(self):
        # 2*x+1 is never zero for integer x, but the affine interval [-1,1]
        # straddles zero. This proof checker must reject, not extrapolate.
        program = {"schema": proof.IR_SCHEMA, "inputs": {"x": [-1, 0]},
                   "steps": [{"name": "twice", "op": "mul", "left": "x", "right": 2},
                             {"name": "odd", "op": "add", "left": "twice", "right": 1}],
                   "return": "odd", "ensures": [{"op": "ne", "left": "result", "right": 0}]}
        with self.assertRaisesRegex(proof.ProofError, "not proved"):
            proof.prove(program)

    def test_cli_prove_and_bad_json(self):
        stdout = io.StringIO()
        with mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps(example()).encode()))), \
             mock.patch("sys.stdout", stdout):
            self.assertEqual(proof.main(["prove", "-"]), 0)
        self.assertTrue(proof.check(example(), json.loads(stdout.getvalue())))
        for data in (b'{"duplicate":1,"duplicate":2}', b'{"x":NaN}',
                     b'{"x":1.0}', b'{"x":' + b'9' * 100 + b'}',
                     b' ' * (proof.MAX_BYTES + 1)):
            with self.subTest(data=data[:32]), \
                 mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(data))), \
                 mock.patch("sys.stderr", io.StringIO()) as stderr:
                self.assertEqual(proof.main(["prove", "-"]), 1)
                self.assertIn("Proof rejected:", stderr.getvalue())

    def test_cli_check_and_tamper(self):
        program = example()
        cert = proof.prove(program)
        with mock.patch.object(proof, "_read_json", side_effect=[program, cert]), \
             mock.patch("sys.stdout", io.StringIO()) as stdout:
            self.assertEqual(proof.main(["check", "program.json", "cert.json"]), 0)
            self.assertIn("Verified:", stdout.getvalue())
        cert["steps"][0]["upper"] = 0
        with mock.patch.object(proof, "_read_json", side_effect=[program, cert]), \
             mock.patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(proof.main(["check", "program.json", "cert.json"]), 1)
            self.assertIn("mismatch", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
