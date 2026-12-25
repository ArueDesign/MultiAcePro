#!/usr/bin/env python3
"""Set the ?v= values of our page files from their content, so browsers load a changed file. Run after editing them.
   --check exits with 1 when a value is out of date."""
import hashlib, os, re, sys
F = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'multiace', 'web', 'frontend')
old = 0
for name, user in (('stage.js', 'arue-ui.js'), ('arue-ui.js', 'index.html'), ('arue.css', 'index.html'),
                   ('tags.js', 'index.html'), ('tags.css', 'index.html')):   # this order matters
    v = hashlib.sha256(open(os.path.join(F, name), 'rb').read()).hexdigest()[:10]
    p = os.path.join(F, user); s = open(p, encoding='utf-8').read()
    n, k = re.subn(r'(%s\?v=)[0-9A-Za-z.]*' % re.escape(name), r'\g<1>' + v, s)
    if not k: sys.exit('%s does not load %s with ?v=' % (user, name))
    if n != s:
        old = 1
        if '--check' not in sys.argv: open(p, 'w', encoding='utf-8').write(n)
print('out of date' if old and '--check' in sys.argv else 'up to date')
sys.exit(1 if old and '--check' in sys.argv else 0)
