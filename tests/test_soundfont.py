"""Audit shipped recordings and all physical-string/velocity mappings."""
from pathlib import Path
import importlib.util
import json
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('verify_soundfont', ROOT / 'scripts/verify_soundfont.py')
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class SteelSoundFontTests(unittest.TestCase):
    def test_original_recordings_and_exhaustive_string_mapping(self):
        manifest = json.loads((ROOT / 'public/soundfont/meta-steel-manifest.json').read_text(encoding='utf-8'))
        actual = verify.audit_steel(ROOT / 'public/soundfont' / manifest['file'], manifest)
        self.assertEqual(actual['routingCombinationsChecked'], 97536)
        self.assertEqual(actual['guitarSampleCount'], 375)
        self.assertEqual(actual['percussionSampleCount'], 32)
        self.assertTrue(actual['originalOggPayloadsVerified'])

    def test_upstream_missing_low_b_and_sample_range_are_explicit(self):
        manifest = json.loads((ROOT / 'public/soundfont/meta-steel-manifest.json').read_text(encoding='utf-8'))
        low_e = next(s for s in manifest['strings'] if s['physicalString'] == 6)
        self.assertNotIn(47, low_e['sampledRoots'])
        self.assertEqual(min(low_e['sampledRoots']), 40)
        # A down-tuned low A at MIDI 33 remains pitched from the SAME low-E
        # string's E2 recording; it must not choose a bass or a generic GM patch.
        low_a = [r for r in low_e['regions'] if r['keys'][0] <= 33 <= r['keys'][1]]
        self.assertEqual(len(low_a), 3)
        self.assertEqual({r['root'] for r in low_a}, {40})


if __name__ == '__main__':
    unittest.main()
