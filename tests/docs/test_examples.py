#!/usr/bin/env python3
"""The examples in docs/ADD-A-TAG.md must work with the real decoder."""
import importlib.util
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location(
    'ace_tag_formats', os.path.join(ROOT, 'multiace', 'klipper', 'extras', 'ace_tag_formats.py'))
tf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tf)
with open(os.path.join(ROOT, 'docs', 'ADD-A-TAG.md'), encoding='utf-8') as f:
    GUIDE = f.read()


class Examples(unittest.TestCase):
    def test_complete_format(self):
        fmt = json.loads(re.search(r'```json\n(.*?)```', GUIDE, re.S).group(1))
        self.assertEqual(tf.validate(fmt), [])
        tag = bytes.fromhex('45584D50504C412B000000002D6CDFFF00BE00E603E8') + bytes(122)
        out, problems = tf.try_format(fmt, tag)
        self.assertEqual(problems, [])
        for key, value in {'brand': 'Example Brand', 'material': 'PLA+', 'min_temp': 190,
                           'max_temp': 230, 'weight_g': 1000}.items():
            self.assertEqual(out[key], value, key)

    def test_match_rows(self):
        rows = [json.loads(m) for m in re.findall(r'^\| `(\{.*?\})` \|', GUIDE, re.M)]
        self.assertGreaterEqual(len(rows), 4)
        for match in rows:
            fmt = {'schema': 'tagformat/1', 'id': 'x', 'name': 'X', 'match': match}
            if '(?P<' not in json.dumps(match):
                fmt['fields'] = {'brand': {'const': 'X'}}
            self.assertEqual(tf.validate(fmt), [], match)

    def test_json_and_query_examples(self):
        for name, match in (('json', {'ndef': {'mime': 'application/example'}}),
                            ('query', {'ndef': {'uri': '^https://example\\.com/'}})):
            text = re.search(r'`"%s": (\{.*?\})`' % name, GUIDE).group(1)
            fmt = {'schema': 'tagformat/1', 'id': 'x', 'name': 'X', 'match': match, name: json.loads(text)}
            self.assertEqual(tf.validate(fmt), [])

    def test_named_values_exist(self):
        part = GUIDE.split('Values that are understood:')[1].split('A value outside')[0]
        for name in re.findall(r'`([a-z0-9_]+)`', part):
            self.assertIn(name, tf.OUTPUT_NAMES)


if __name__ == '__main__':
    unittest.main()
