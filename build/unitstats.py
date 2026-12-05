# Champion- und Item-Statistiken von MetaTFT (Explorer-API) für die Champion-Seite und den Item-Explorer.
# Pro Champion: Sterne-Stufen, Anzahl Items, jedes Item (auch Artefakte, strahlende Items, Embleme)
# mit Ø Platz / Top 4 / Sieg / Spiele, und die häufigsten kompletten 3-Item-Builds.
import json, urllib.request, concurrent.futures as cf

API = 'https://api-hc.metatft.com/tft-explorer-api'


def _get(path, queue):
    sep = '&' if '?' in path else '?'
    url = f'{API}/{path}{sep}formatnoarray=true&compact=true&queue={queue}&patch=current&days=3&permit_filter_adjustment=true'
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=60).read()).get('data', [])


def _st(pc):
    n = sum(pc)
    if not n:
        return None
    return {'n': n, 'avg': round(sum((i + 1) * c for i, c in enumerate(pc)) / n, 3),
            'top4': round(sum(pc[:4]) / n, 4), 'win': round(pc[0] / n, 4)}


def category(api, z_item):
    tags = (z_item or {}).get('tags') or []
    if 'Artifact' in api or 'Artifact' in tags:
        return 'artifact'
    if 'Radiant' in api or 'Radiant' in tags:
        return 'radiant'
    if 'Emblem' in api:
        return 'emblem'
    if api.startswith('DA_Component_'):
        return 'component'
    if (z_item or {}).get('composition'):
        return 'craft'
    return 'other'


def build(z, uname, queue):
    zitems = {i['apiName']: i for i in z['items']}
    iname = {a: (i.get('name') or a) for a, i in zitems.items()}

    def nm(a):
        return iname.get(a, a)

    total = _st(_get('total', queue)[0]['placement_count'])
    games = total['n'] // 8 if total else 0

    # Champions gesamt und nach Sterne-Stufe
    units = {}
    for r in _get('units', queue):
        a = r.get('units')
        if not a:
            continue
        n = uname(a)
        if not n:
            continue
        s = _st(r['placement_count'])
        if s:
            s['pick'] = round(s['n'] / max(1, games), 3)
            units[n] = {'api': a, **s, 'stars': {}, 'nitems': {}, 'items': [], 'builds': []}
    for r in _get('unit_tier', queue):
        a = r.get('unit_tier')
        if not a or '_' not in a:
            continue
        api, star = a.rsplit('_', 1)
        if star not in ('1', '2', '3', '4'):
            continue
        n = uname(api)
        if n in units:
            s = _st(r['placement_count'])
            if s:
                units[n]['stars'][star] = s

    # Pro Champion: jedes Item und die häufigsten Builds
    def per_unit(n):
        u = units[n]
        api = u['api']
        items = []
        try:
            for r in _get(f'unit_items/{api}', queue):
                key = r.get('unit_items')
                if not key or '&' not in key:
                    continue
                ia = key.split('&', 1)[1]
                if ia.startswith('TFT_Emblem_CHANGEME'):
                    continue
                s = _st(r['placement_count'])
                if not s or s['n'] < max(150, u['n'] * 0.002):
                    continue
                items.append({'i': nm(ia), 'a': ia, 'c': category(ia, zitems.get(ia)), **s})
        except Exception:
            pass
        builds = []
        try:
            for r in _get(f'unit_builds?unit_unique={api}-1', queue) + _get(f'unit_builds?unit_unique={api}-2', queue):
                key = r.get('unit_builds')
                if not key or not key.startswith(api + '&'):
                    continue
                its = key.split('&', 1)[1].split('|')
                if len(its) < 3:
                    continue
                s = _st(r['placement_count'])
                if not s:
                    continue
                k = '|'.join(its)
                old = next((b for b in builds if b['k'] == k), None)
                if old:  # aus beiden Abfragen: die größere Zahl nehmen
                    if s['n'] > old['n']:
                        old.update(s)
                    continue
                builds.append({'k': k, 'i': [nm(x) for x in its], **s})
        except Exception:
            pass
        builds = [b for b in builds if b['n'] >= max(100, u['n'] * 0.002)]
        builds.sort(key=lambda b: -b['n'])
        for b in builds:
            b.pop('k', None)
        return n, items, builds[:15]

    with cf.ThreadPoolExecutor(6) as ex:
        for n, items, builds in ex.map(per_unit, list(units)):
            units[n]['items'] = sorted(items, key=lambda x: -x['n'])
            units[n]['builds'] = builds

    try:
        for r in json.loads(urllib.request.urlopen(urllib.request.Request(
                f'https://api-hc.metatft.com/tft-stat-api/units_distribution?queue={queue}&patch=current&days=3',
                headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read())['results']:
            n = uname(r['unit'])
            if n in units:
                s = _st(r['places'])
                if s:
                    units[n]['nitems'][str(r['numItems'])] = s
    except Exception:
        pass

    # Items gesamt
    allitems = {}
    for r in _get('items', queue):
        a = r.get('items')
        if not a or a.startswith('TFT_Emblem'):
            continue
        s = _st(r['placement_count'])
        if s and s['n'] >= 200:
            allitems[nm(a)] = {'a': a, 'c': category(a, zitems.get(a)), 'icon': (zitems.get(a) or {}).get('icon'), **s}
    for u in units.values():
        for it in u['items']:
            if it['i'] not in allitems:
                allitems[it['i']] = {'a': it['a'], 'c': it['c'], 'icon': (zitems.get(it['a']) or {}).get('icon')}
    return {'games': games, 'total': total, 'units': units, 'items': allitems, 'queue': queue}
