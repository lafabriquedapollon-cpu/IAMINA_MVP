"""Contract tests for qualification-only bootstrap preparation."""
from pathlib import Path
import sys
import subprocess
import json
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_h4_isolated_bootstrap import ANCHOR, CONTROLLER_GATE, LOADER, MARKER, strip_startup


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        self.source = (Path(__file__).resolve().parents[2] /
                       "frontend/web/flutter_bootstrap.js").read_text(encoding="utf-8")
        self.suffix = self.source[self.source.index(ANCHOR):]
        self.prefix = "// generated Flutter code\n" + LOADER + "\n\n"
        self.compiled = self.prefix + self.suffix

    def test_preserve_prefix_remove_only_custom_suffix(self):
        self.assertEqual(strip_startup(self.compiled, self.source),
                         self.prefix.replace(LOADER, CONTROLLER_GATE + "\n" + LOADER) + MARKER + "\n")

    def test_refuse_controlled_document_before_loader(self):
        edited = strip_startup(self.compiled, self.source)
        self.assertLess(edited.index(CONTROLLER_GATE), edited.index(LOADER))
        # Execute the generated bootstrap with independent loader/network/storage
        # counters. This is a logic test, not evidence of legacy revocation.
        js = r"""
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
for (const [kind, expected] of [['none', 1], ['unavailable', 1], ['controlled', 0], ['getter-error', 0]]) {
  let loads = 0, refused = false;
  const navigator = kind === 'unavailable' ? {} : {serviceWorker: {controller: kind === 'controlled' ? {} : null}};
  if (kind === 'getter-error') Object.defineProperty(navigator, 'serviceWorker', {get(){throw Error('inaccessible')}});
  try {
    vm.runInNewContext(source, {
      navigator, URL, document: {baseURI: 'https://cutover.example.invalid/'},
      _flutter: {loader: {load(){loads++}}},
    });
  } catch (e) { refused = true; if(kind==='controlled') assert.match(e.message, /IAMINA_CUTOVER_CONTROLLED_DOCUMENT_REFUSED/); }
  assert.equal(loads, expected, kind);
  assert.equal(refused, expected === 0, kind);
}
"""
        subprocess.run(["node", "-e", js], input=json.dumps(edited),
                       text=True, check=True, timeout=15)

    def test_reject_compiled_drift(self):
        with self.assertRaises(AssertionError):
            strip_startup(self.compiled.replace("registerIaminaServiceWorker", "different"), self.source)

    def test_reject_duplicate_anchor(self):
        with self.assertRaises(AssertionError):
            strip_startup(self.compiled + self.suffix, self.source)

    def test_reject_missing_loader(self):
        with self.assertRaises(AssertionError):
            strip_startup(self.compiled.replace(LOADER, "other();"), self.source)

    def test_reject_unexpected_prefix_tail(self):
        with self.assertRaises(AssertionError):
            strip_startup(self.prefix + "unexpected();\n" + self.suffix, self.source)

    def test_reject_already_transformed(self):
        with self.assertRaises(AssertionError):
            strip_startup(strip_startup(self.compiled,self.source), self.source)


if __name__ == "__main__":
    unittest.main()
