#!/usr/bin/env python3
"""Verdict chiffré de la passe O : transparence, ombre, panneaux, questions, vocal.

Usage : python3 verifier-passe-o.py [tag]   (lit qa-passe-o-<tag>.json + captures)
Sort un tableau lisible et un code de sortie 1 si un critère échoue.
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageStat

RACINE = Path('/srv/preview/carte/da-robot')
tag = sys.argv[1] if len(sys.argv) > 1 else 'astra-p'
data = json.loads((RACINE / f'qa-passe-o-{tag}.json').read_text())
echecs = []


def lum(im, x, y, r=6):
    x, y = int(x), int(y)
    px = [im.getpixel((i, j)) for i in range(x - r, x + r) for j in range(y - r, y + r)]
    return sum(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in px) / len(px)


def verifier(nom, condition, detail):
    print(('OK   ' if condition else 'ECHEC') + f'  {nom} : {detail}')
    if not condition:
        echecs.append(nom)


for taille, v in data['sizes'].items():
    print(f'\n--- {taille} {v["viewport"]}')
    a = v['agent']
    verifier(f'{taille}/scene', a['drawCalls'] <= 20 and a['triangles'] <= 12000,
             f'{a["drawCalls"]} draw calls, {a["triangles"]} triangles, {a["points"]} points')
    verifier(f'{taille}/cadre', not any(v['problems'].values()),
             f'scroll {v["problems"]["scrollX"]}/{v["problems"]["scrollY"]}, agent coupé {v["problems"]["agentClipped"]}, '
             f'panneau sur agent {v["problems"]["askOverAgent"]}')
    verifier(f'{taille}/titre centré', abs(v['title']['centerDelta']) <= 2, f'décalage {v["title"]["centerDelta"]} px')
    alpha = v['ask']['style']['bg']
    verifier(f'{taille}/panneau transparent', 'rgba' in alpha or '0.0' in alpha, alpha)
    verifier(f'{taille}/flou', 'blur' in (v['ask']['style']['filter'] or ''), v['ask']['style']['filter'])
    longs = [s for s in v['suggestions'] if s['chars'] > 40]
    verifier(f'{taille}/questions courtes', not longs,
             ' / '.join(f'{s["chars"]}c' for s in v['suggestions']) or 'aucune')

    im = Image.open(RACINE / f'passe-o-{tag}-{taille}.png').convert('RGB')
    box = a['box']
    cx, cy = (box['left'] + box['right']) / 2, (box['top'] + box['bottom']) / 2
    dedans = lum(im, cx, cy)
    # Le mur derrière l'agent : même hauteur, 90 px à gauche du cube.
    dehors = lum(im, box['left'] - 90, cy)
    ratio = dedans / dehors if dehors else 0
    verifier(f'{taille}/agent transparent', ratio >= 0.6, f'{dedans:.0f} contre {dehors:.0f} (mur) = {ratio:.0%}')
    # Ombre : balayage de la bande sous le cube (l'ombre est décalée par la lumière),
    # comparé à la médiane du sol à la même hauteur, loin sur les côtés.
    def mediane(valeurs):
        valeurs = sorted(valeurs)
        return valeurs[len(valeurs) // 2]

    bas = int(min(im.height - 12, box['bottom'] + 6))
    haut = int(min(im.height - 12, box['bottom'] + 70))
    sous = [lum(im, x, y, 4) for y in range(bas, haut, 8) for x in range(int(max(12, box['left'] - 30)), int(min(im.width - 12, box['right'] + 30)), 20)]
    cote = [lum(im, x, y, 4) for y in range(bas, haut, 8)
            for x in (int(max(12, box['left'] - 260)), int(min(im.width - 12, box['right'] + 260)))]
    sombre, reference = min(sous), mediane(cote)
    contraste = (reference - sombre) / reference if reference else 0
    verifier(f'{taille}/ombre lisible', contraste >= 0.08, f'{-contraste:.0%} de contraste sous le cube')
    # Contact : le sol immédiatement sous le cube doit être plus sombre que loin.
    # Sous 200 px de large, la zone de contact fait quelques pixels : on informe sans trancher.
    largeur = box['right'] - box['left']
    proche = lum(im, cx, box['bottom'] + 10, 4)
    if largeur >= 200:
        verifier(f'{taille}/contact', proche <= reference - 4, f'{proche:.0f} contre {reference:.0f}')
    else:
        print(f'INFO   {taille}/contact : {proche:.0f} contre {reference:.0f} (agent {largeur:.0f} px, trop petit pour trancher)')

errors = data.get('errors') or []
verifier('console', not errors, f'{len(errors)} erreur(s)' + (f' — {errors[0][:120]}' if errors else ''))

print('\nVERDICT :', 'conforme' if not echecs else 'à corriger → ' + ', '.join(echecs))
sys.exit(0 if not echecs else 1)
