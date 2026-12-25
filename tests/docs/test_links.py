"""Every picture and file the README and the guides point to is in the
repository."""
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
LINK = re.compile(r'\]\(\s*<?([^)\s>]+)|\b(?:src|srcset|href)="([^"]+)"')


def pages():
    names = [n for n in sorted(os.listdir(REPO)) if n.endswith('.md')]
    docs = os.path.join(REPO, 'docs')
    return names + ['docs/' + n for n in sorted(os.listdir(docs))
                    if n.endswith('.md')]


class Links(unittest.TestCase):
    def test_files_exist(self):
        missing = []
        for page in pages():
            with open(os.path.join(REPO, page), encoding='utf-8') as f:
                text = re.sub(r'```.*?```|`[^`\n]*`', '', f.read(),
                              flags=re.S)
            for link in sorted({a or b for a, b in LINK.findall(text)}):
                for target in link.split(','):
                    target = target.strip().split(' ')[0].split('#')[0]
                    if not target or re.match(r'[a-z]+:|/|\.\./\.\./',
                                              target):
                        continue
                    if not os.path.exists(os.path.join(
                            REPO, os.path.dirname(page), target)):
                        missing.append('%s: %s' % (page, target))
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
