#!/usr/bin/env python3
"""Format the config files: only whitespace changes, and only when the servers' own
parsers read the file the same before and after.

    tools/fmt.py HJSON2JSON SMCCHECK [--check] [FILE...]

With no FILE: every .hjson, freak_fortress_2/*.cfg and stripper/*.cfg the repo tracks.
--check: change nothing, list the files that would change (exit 1 if any).

The format:
- .cfg (SourceMod KeyValues: FF2, Stripper): indented with tabs, one tab per section
  level; tokens on a line separated by one space, except that the values of a run of
  "key" "value" lines (no blank line, comment line or section between) line up, padded
  with spaces; a key over 32 characters or far longer than the rest keeps one space. Comments kept where they
  are.
- .hjson: indented with two spaces per level; the rest of each line as it was (an
  unquoted hjson value runs to the end of its line, so nothing inside a line is touched).
- Every file: LF line endings, no trailing spaces, at most one blank line in a row, no
  blank lines at the start or end, one newline at the end. A UTF-8 BOM stays.

Nothing else changes: no line is split or joined, no quote added or removed. A file is
written only if it parses, and its parse (hjson2json's JSON, smccheck --dump's sections,
keys and values) is the same after: otherwise it is left as it is and named on stderr.
"""
import os, re, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOM = '\ufeff'
VALUE = re.compile(r'(-?\d[\d.eE+-]*|true|false|null)(?=\s*([,}\]]|$|#|//))')


def common(lines):
    """Trailing spaces off, blank runs to one, no blank lines at either end."""
    out = []
    for l in lines:
        l = l.rstrip(' \t\r\v\f')
        if not l and (not out or not out[-1]):
            continue
        out.append(l)
    while out and not out[-1]:
        out.pop()
    return out


def kv_tokens(line):
    """Split a KeyValues line as SourceMod's SMC parser does: quoted strings (to the
    closing quote not after a backslash, or the line end), { and }, unquoted words, and a
    comment (//, ; or /* to its end) kept verbatim at the end. Returns (tokens, comment,
    opens_block_comment) or None for a line this formatter does not touch."""
    toks, i, n = [], 0, len(line)
    while i < n:
        c = line[i]
        if c in ' \t\v\f\r':
            i += 1
        elif c == '"':
            j = i + 1
            while j < n and not (line[j] == '"' and line[j - 1] != '\\'):
                j += 1
            toks.append(line[i:j + 1])
            i = j + 1
        elif c == ';' or line.startswith('//', i):
            return toks, line[i:], False
        elif line.startswith('/*', i):
            end = line.find('*/', i + 2)
            if end < 0:
                return toks, line[i:], True
            if line[end + 2:].strip():
                return None   # code after an inline /* */: left as it is
            return toks, line[i:], False
        elif c in '{}':
            toks.append(c)
            i += 1
        else:
            j = i
            while j < n and line[j] not in ' \t\v\f\r"{};' and not line.startswith('//', j) \
                    and not line.startswith('/*', j):
                j += 1
            toks.append(line[i:j])
            i = j
    return toks, '', False


ALIGN_GAP = 12   # a key this much longer than the next shorter one is not aligned to
ALIGN_MAX = 32   # nor a key longer than this (FF2's file lists: paths as keys)


def align(out, group):
    """Line up the values of a run of key/value lines: pad each key with spaces to the
    longest one. Keys over ALIGN_MAX, and a few keys far longer than the rest (a jump of more than ALIGN_GAP in
    the sorted lengths) keep one space instead of pushing every value right."""
    if len(group) < 2:
        return
    lens = sorted(len(g[2]) for g in group if len(g[2]) <= ALIGN_MAX)
    if len(lens) < 2:
        return
    width = lens[0]
    for n in lens[1:]:
        if n - width > ALIGN_GAP:
            break
        width = n
    for i, indent, key, value, comment in group:
        pad = ' ' * (width - len(key) + 1) if len(key) <= width else ' '
        out[i] = indent + key + pad + value + (' ' + comment if comment else '')


def format_kv(text):
    lines = text.replace('\r\n', '\n').split('\n')
    out, depth, in_comment, group = [], 0, False, []

    def flush():
        align(out, group)
        group.clear()

    for raw in lines:
        if in_comment:   # inside a /* */ over several lines: as it is
            flush()
            out.append(raw)
            if '*/' in raw:
                in_comment = False
            continue
        r = kv_tokens(raw)
        if r is None:
            flush()
            out.append(raw)
            continue
        toks, comment, opens = r
        if not toks and not comment:
            flush()
            out.append('')
            continue
        lead = depth - 1 if toks and toks[0] == '}' else depth
        indent = '\t' * max(lead, 0)
        pair = len(toks) == 2 and not opens and '{' not in toks and '}' not in toks
        if not pair:
            flush()
        body = ' '.join(toks)
        if comment:
            body = body + ' ' + comment if body else comment
        if pair:
            group.append((len(out), indent, toks[0], toks[1], comment))
        out.append(indent + body)
        depth = max(depth + toks.count('{') - toks.count('}'), 0)
        in_comment = opens
    flush()
    return '\n'.join(common(out)) + '\n'


def hjson_depth_change(line, state):
    """Brackets that open or close on an hjson line, outside strings, comments and
    quoteless values. state carries a ''' string over lines. Returns (leading closers,
    net change)."""
    i, n, net, lead, first = 0, len(line), 0, 0, True
    if state['ml']:
        end = line.find("'''")
        if end < 0:
            return 0, 0
        state['ml'] = False
        i, first = end + 3, False
    after_colon = False   # a value starts here: quoteless runs to the line end
    while i < n:
        c = line[i]
        if c in ' \t':
            i += 1
            continue
        if c == '#' or line.startswith('//', i):
            break
        if line.startswith('/*', i):
            end = line.find('*/', i + 2)
            if end < 0:
                break
            i = end + 2
            continue
        if line.startswith("'''", i):
            end = line.find("'''", i + 3)
            if end < 0:
                state['ml'] = True
                break
            i, first, after_colon = end + 3, False, False
            continue
        if c in '"\'':
            j = i + 1
            while j < n and line[j] != c:
                j += 2 if line[j] == '\\' else 1
            i, first, after_colon = j + 1, False, False
            continue
        if c in '{[':
            state['stack'].append(c)
            net += 1
            i, first, after_colon = i + 1, False, False
            continue
        if c in '}]':
            if state['stack']:
                state['stack'].pop()
            net -= 1
            if first:
                lead += 1
            i, after_colon = i + 1, False
            continue
        if c == ',':
            i, first = i + 1, False
            continue
        if c == ':':
            i, first, after_colon = i + 1, False, True
            continue
        # a value: a number or true/false/null ends at , } ] or a space; any other
        # quoteless value runs to the line end. Else a key, up to its colon.
        if after_colon or state['stack'][-1:] == ['[']:
            m = VALUE.match(line, i)
            if not m:
                break
            i, first, after_colon = m.end(), False, False
            continue
        j = i
        while j < n and line[j] not in ':{}[],' and not line[j].isspace():
            j += 1
        i, first = j, False
    return lead, net


def format_hjson(text):
    lines = text.replace('\r\n', '\n').split('\n')
    out, depth, state = [], 0, {'ml': False, 'stack': []}
    for raw in lines:
        if state['ml']:   # inside a ''' string: as it is
            out.append(raw)
            hjson_depth_change(raw, state)
            continue
        s = raw.strip(' \t')
        if not s:
            out.append('')
            continue
        lead, net = hjson_depth_change(s, state)
        out.append('  ' * max(depth - lead, 0) + s)
        depth = max(depth + net, 0)
    return '\n'.join(common(out)) + '\n'


def parsed(path, tools, text):
    """What the servers' parser reads from text (as path's kind), or None if it fails."""
    hj, smc = tools
    with tempfile.NamedTemporaryFile('w', suffix=os.path.splitext(path)[1], delete=False,
                                     encoding='utf-8', newline='') as f:
        f.write(text)
        tmp = f.name
    try:
        if path.endswith('.hjson'):
            cmd = [hj, tmp]
        else:
            stripper = os.path.relpath(path, ROOT).startswith('stripper' + os.sep)
            cmd = [smc, '--dump'] + (['--stripper'] if stripper else []) + [tmp]
        r = subprocess.run(cmd, capture_output=True)
        # smccheck: 1 is a warning (the dump is whole), 2 a parse error
        return r.stdout if r.returncode == 0 or (r.returncode == 1 and smc in cmd) else None
    finally:
        os.unlink(tmp)


def main():
    args = sys.argv[1:]
    check = '--check' in args
    args = [a for a in args if a != '--check']
    if len(args) < 2:
        sys.exit(__doc__)
    tools, files = args[:2], args[2:]
    if not files:
        out = subprocess.run(['git', '-C', ROOT, 'ls-files', '*.hjson', 'freak_fortress_2/*.cfg',
                              'stripper/*.cfg'], capture_output=True, text=True, check=True)
        files = [os.path.join(ROOT, f) for f in out.stdout.split()]
    changed, skipped = [], []
    for path in sorted(files):
        if not os.path.isfile(path) or not path.endswith(('.hjson', '.cfg')):
            continue
        with open(path, 'rb') as f:
            data = f.read()
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            skipped.append((path, 'not UTF-8'))
            continue
        bom = text.startswith(BOM)
        body = text[1:] if bom else text
        new = (format_hjson if path.endswith('.hjson') else format_kv)(body)
        new = (BOM if bom else '') + new
        if new == text:
            continue
        before, after = parsed(path, tools, text), parsed(path, tools, new)
        if before is None:
            skipped.append((path, 'does not parse'))
            continue
        if before != after:
            skipped.append((path, 'would read differently formatted'))
            continue
        changed.append(path)
        if not check:
            with open(path, 'w', encoding='utf-8', newline='') as f:
                f.write(new)
    for path, why in skipped:
        print('%s: left as it is (%s)' % (os.path.relpath(path, ROOT), why), file=sys.stderr)
    for path in changed:
        print(os.path.relpath(path, ROOT))
    sys.exit(1 if check and changed else 0)


if __name__ == '__main__':
    main()
