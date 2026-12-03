#!/usr/bin/env python3
"""Map data for a git repo, read only from git.

Usage: mapdata.py REPO [ALIAS=CANONICAL ...] > map.json

Turns are the first-parent commits of HEAD, oldest first.
Civilization of a commit: first Co-authored-by name, else the author name (after aliases).
Citizen of a commit: its Claude-Session trailer, else "<civ> (no session)".
Owner of a file at a turn: the commit `git log -1 <turn> -- <file>` returns. Computed down the first-parent line:
a commit that changes the file owns it; a merge passes ownership through the first parent it kept the file from
unchanged, and owns the file itself only if it matches no parent.
Contested at a merge turn: files changed on both sides since the merge base.
No layout here: web_export.py places every repo's island in the shared archipelago sea.
"""
import json, subprocess, sys

repo, aliases = sys.argv[1], dict(a.split('=', 1) for a in sys.argv[2:])


def git(*args):
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=True).stdout


def lines(s):
    return [l for l in s.split('\n') if l]


# --- commits -------------------------------------------------------------
F, R = '\x1f', '\x1e'
fmt = R + F.join(['%H', '%P', '%an', '%ad', '%s',
                  '%(trailers:key=Co-authored-by,valueonly,separator=%x1d)',
                  '%(trailers:key=Claude-Session,valueonly,separator=%x1d)'])
commits, cidx = [], {}
for rec in git('log', '--reverse', '--topo-order', '--date=short', f'--format={fmt}').split(R)[1:]:
    h, parents, author, date, subject, coauth, session = rec.rstrip('\n').split(F)
    author = aliases.get(author, author)
    co = coauth.split('\x1d')[0].split('<')[0].strip() if coauth.strip() else ''
    civ = aliases.get(co, co) if co else author
    sid = session.split('\x1d')[0].strip().rsplit('session_', 1)[-1] if session.strip() else ''
    cidx[h] = len(commits)
    commits.append(dict(h=h[:7], d=date, s=subject, a=author, civ=civ,
                        cit=f'session …{sid[-6:]}' if sid else f'{civ} (no session)',
                        merge=len(parents.split()) > 1))

civs = sorted({c['civ'] for c in commits}, key=lambda v: (-sum(c['civ'] == v for c in commits), v))
citizens = sorted({(c['civ'], c['cit']) for c in commits},
                  key=lambda k: (civs.index(k[0]), -sum((c['civ'], c['cit']) == k for c in commits), k[1]))

# --- turns ---------------------------------------------------------------
turn_hashes = lines(git('rev-list', '--first-parent', '--reverse', 'HEAD'))
paths, pidx = [], {}


def pid(p):
    if p not in pidx:
        pidx[p] = len(paths)
        paths.append(p)
    return pidx[p]


turns, prev_tree, prev_owner, prev = [], set(), {}, None
for t in turn_hashes:
    tree = set(lines(git('ls-tree', '-r', '--name-only', t)))
    ps = git('log', '-1', '--format=%P', t).split()
    differs = [set(lines(git('diff-tree', '-r', '--no-renames', '--name-only', q, t))) for q in ps]
    owner = {}
    for p in tree:  # same history simplification as `git log -1 -- p`: follow the first parent the file is unchanged from
        k = next((i for i, d in enumerate(differs) if p not in d), None)
        owner[p] = cidx[t] if k is None else prev_owner[p] if k == 0 else \
            cidx[git('log', '-1', '--format=%H', ps[k], '--', p).strip()]
    moves = lines(git('rev-list', '--reverse', '--topo-order', t, *([f'^{prev}'] if prev else [])))
    contested = []
    if len(ps) == 2:
        base = git('merge-base', ps[0], ps[1]).strip()
        both = set(lines(git('diff', '--no-renames', '--name-only', base, ps[0]))) & \
               set(lines(git('diff', '--no-renames', '--name-only', base, ps[1])))
        for p in sorted(both):
            contested.append(dict(p=pid(p),
                                  main=[cidx[h] for h in lines(git('rev-list', f'{base}..{ps[0]}', '--', p))],
                                  branch=[cidx[h] for h in lines(git('rev-list', f'{base}..{ps[1]}', '--', p))]))
    turns.append(dict(c=cidx[t],
                      add=[pid(p) for p in sorted(tree - prev_tree)],
                      rm=[pid(p) for p in sorted(prev_tree - tree)],
                      own=[[pid(p), owner[p]] for p in sorted(tree) if owner.get(p) != prev_owner.get(p)],
                      moves=[cidx[h] for h in moves],
                      contested=contested))
    prev_tree, prev_owner, prev = tree, owner, t

# files each commit touched (mapped paths only), same rule as ownership
touched, cur = {}, None
for l in git('log', '--no-renames', '--cc', '--format=@%H', '--name-only', 'HEAD').split('\n'):
    if l.startswith('@'):
        cur = touched.setdefault(cidx[l[1:]], [])
    elif l in pidx:
        cur.append(pidx[l])


def region(p):
    return p.split('/')[0] if '/' in p else '(root)'


def group(p):
    parts = p.split('/')
    return '/'.join(parts[:2]) if len(parts) > 2 else region(p)


origin = git('remote', 'get-url', 'origin').strip()
json.dump(dict(repo=origin, head=turn_hashes[-1][:7],
               civs=civs, citizens=[list(k) for k in citizens],
               commits=[dict(h=c['h'], d=c['d'], s=c['s'], a=c['a'], civ=civs.index(c['civ']),
                             cit=citizens.index((c['civ'], c['cit'])), merge=c['merge'],
                             f=sorted(touched.get(i, []))) for i, c in enumerate(commits)],
               paths=[dict(p=p, r=region(p), g=group(p)) for p in paths],
               turns=turns), sys.stdout, separators=(',', ':'))
