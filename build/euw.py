# EUW Live: was die Top-Spieler auf dem Live-Server (EU West, Ranked) gerade spielen.
# Quelle: die öffentliche API hinter lolchess.gg (tft.dakgg.io). Wir laden die letzten Ranked-Spiele
# der Top-Spieler und werten alle 8 Boards jeder Lobby aus.
import json, re, statistics, urllib.request, urllib.parse, collections, concurrent.futures as cf

API = 'https://tft.dakgg.io/api/v1'
TOP_N = 60
MIN_BOARDS = 25


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=40).read())


def _norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def build(out):
    lb = _get(f'{API}/leaderboards/summoners/euw1?page=1')
    season = lb['meta'].get('season')
    top = lb['summonerRankings'][:TOP_N]
    if len(top) < TOP_N:
        top += _get(f'{API}/leaderboards/summoners/euw1?page=2')['summonerRankings'][:TOP_N - len(top)]
    top_ids = {t['puuid'] for t in top}

    def matches(s):
        n = urllib.parse.quote(f"{s['gameName']}-{s['tagLine']}")
        try:
            return _get(f'{API}/summoners/euw1/{n}/matches?season={season}').get('matches', [])
        except Exception:
            return []

    M = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for ms in ex.map(matches, top):
            for m in ms:
                if m.get('queueId') == 1100:
                    M[m['matchId']] = m
    if len(M) < 30:
        raise RuntimeError(f'zu wenige EUW-Spiele ({len(M)})')

    # Namen von dakgg auf die Namen der Seite abbilden
    site_units = {u['n'] for u in out['units']}
    site_traits = set(out['traits'])
    site_items = {_norm(i): i for i in out['items']}
    names = {}
    for kind in ('champions', 'traits', 'items'):
        for o in _get(f'{API}/data/{kind}?hl=en').get(kind, []):
            if o.get('ingameKey'):
                names[o['ingameKey']] = o['name']

    def unit(k):
        if 'TrueDamage' in k:
            return 'Akali TD'
        if 'Seraphine' in k:
            return 'Seraphine'
        n = names.get(k) or re.sub(r'^DA_|19.*$', '', k)
        if n in site_units:
            return n
        for s in site_units:
            if _norm(s) == _norm(n):
                return s
        return None

    def item(k):
        n = names.get(k) or re.sub(r'^DA_|19$', '', k)
        return site_items.get(_norm(n), n)

    def trait(k):
        n = names.get(k) or k
        return n if n in site_traits else n

    role = {u['n']: u.get('role', {}) for u in out['units']}

    # Jedes Board einer Comp zuordnen: stärkster aktiver Trait + Carry (Unit mit 3 Items, teuerste zuerst)
    boards = []
    for m in M.values():
        for p in m['participants']:
            us = [(unit(u['character_id']), u) for u in p.get('units', [])]
            us = [(n, u) for n, u in us if n]
            tr = sorted([t for t in p.get('traits', []) if t['tier_current'] > 0 and t['tier_total'] > 1],
                        key=lambda t: (-t['style'], -t['num_units']))
            car = sorted([(n, u) for n, u in us if len(u['items']) >= 3], key=lambda x: (-x[1]['rarity'], -x[1]['tier']))
            if not tr or not car:
                continue
            boards.append({'pl': p['placement'], 'top': p['puuid'] in top_ids, 'lvl': p['level'],
                           'trait': trait(tr[0]['name']), 'car': car[0][0],
                           'units': {n: {'s': u['tier'], 'i': [item(i) for i in u['items']]} for n, u in us}})

    groups = collections.defaultdict(list)
    for b in boards:
        groups[(b['trait'], b['car'])].append(b)

    # Positionen aus den PBE-Comps der Seite übernehmen (Riot speichert keine Positionen)
    pos_votes = collections.defaultdict(collections.Counter)
    for c in out['comps']:
        for u, p in (c.get('pos') or {}).items():
            pos_votes[u][tuple(p)] += c.get('n', 1)

    comps = []
    for (tname, car), bs in groups.items():
        n = len(bs)
        if n < MIN_BOARDS:
            continue
        cnt = collections.Counter(u for b in bs for u in b['units'])
        size = round(statistics.median(len(b['units']) for b in bs))
        final = [u for u, k in cnt.most_common() if k / n >= 0.3][:max(size, 7)]
        if car not in final:
            final = [car] + final[:-1]
        stars = {}
        for u in final:
            ss = [b['units'][u]['s'] for b in bs if u in b['units']]
            stars[u] = collections.Counter(ss).most_common(1)[0][0]
        items = {}
        for u in final:
            held = [b for b in bs if u in b['units'] and b['units'][u]['i']]
            if len(held) / n < 0.25:
                continue
            ic = collections.Counter(i for b in held for i in b['units'][u]['i'])
            best = [i for i, _ in ic.most_common(3)]
            # Ø Platz, wenn die Unit mindestens 2 dieser 3 Items hat
            with_best = [b['pl'] for b in held if len(set(b['units'][u]['i']) & set(best)) >= 2]
            items[u] = {'i': best, 'n': len(held), 'avg': round(sum(b['pl'] for b in held) / len(held), 2),
                        'avgBest': round(sum(with_best) / len(with_best), 2) if with_best else None,
                        'alt': [i for i, _ in ic.most_common(6)[3:]]}
        carry = [car] + [u for u in final if u != car and u in items and len(items[u]['i']) >= 3
                         and items[u]['n'] / n >= 0.4 and not role.get(u, {}).get('tank')][:1]
        tanks = sorted([u for u in final if u in items and role.get(u, {}).get('tank')], key=lambda u: -items[u]['n'])
        pos = {}
        for u in final:
            if pos_votes[u]:
                pos[u] = list(pos_votes[u].most_common(1)[0][0])
        tp = [b['pl'] for b in bs if b['top']]
        comps.append({
            'id': 'euw-' + _norm(tname) + '-' + _norm(car), 'name': f'{tname} {car}', 'trait': tname,
            'n': n, 'avg': round(sum(b['pl'] for b in bs) / n, 2),
            'top4': round(sum(b['pl'] <= 4 for b in bs) / n, 3), 'win': round(sum(b['pl'] == 1 for b in bs) / n, 3),
            'lvl': round(sum(b['lvl'] for b in bs) / n, 1),
            'topN': len(tp), 'topAvg': round(sum(tp) / len(tp), 2) if tp else None,
            'final': final, 'stars': stars, 'items': items, 'carry': carry, 'tank': tanks[:2], 'pos': pos,
            'freq': {u: round(cnt[u] / n, 2) for u in final},
            'flex': [u for u, k in cnt.most_common() if u not in final and k / n >= 0.15][:4],
        })
    comps.sort(key=lambda c: c['avg'])

    by_trait = collections.defaultdict(list)
    for b in boards:
        if b['top']:
            by_trait[b['trait']].append(b['pl'])
    lb_top = [{'n': f"{t['gameName']}#{t['tagLine']}", 'tier': t.get('tier'), 'rank': t.get('rank'), 'lp': t.get('leaguePoints')}
              for t in top[:10]]
    return {'season': season, 'games': len(M), 'boards': len(boards), 'players': len(top),
            'patch': next(iter(M.values())).get('gameVersion'),
            'cut': {'tier': top[-1].get('tier'), 'rank': top[-1].get('rank'), 'lp': top[-1].get('leaguePoints')},
            'leaders': lb_top, 'comps': comps,
            'topTraits': sorted([{'t': t, 'n': len(v), 'avg': round(sum(v) / len(v), 2),
                                  't4': round(sum(x <= 4 for x in v) / len(v), 3)} for t, v in by_trait.items() if len(v) >= 15],
                                key=lambda x: -x['n'])[:12]}


if __name__ == '__main__':
    import sys
    d = json.load(open(sys.argv[1]))
    r = build(d)
    print(r['games'], r['boards'], len(r['comps']))
    for c in r['comps'][:12]:
        print(c['avg'], c['n'], c['name'], c['final'], c['carry'], c['tank'], {u: x['i'] for u, x in c['items'].items()})
