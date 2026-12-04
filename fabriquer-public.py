#!/usr/bin/env python3
"""Fabrique la copie publique de la page depuis index.html.

Ce qui change, et rien d'autre :
  1. le jeton d'API disparaît (valeur vide, en-tête inutile) ;
  2. les routes /api/pensee/* pointent vers /api/public/pensee/* (le relais).

Le flux (`pensees.json`, `pensee.json`, `profond.json`) reste lu, mais c'est le relais
qui le fabrique : il ne contient aucune session, seulement une boîte d'attente neutre.
Servie ailleurs que par le relais, la page tombe simplement en repli sans rien fuiter.

`three.module.min.js` est copié à côté, l'importmap le référence en relatif.
"""
import os
import re
import shutil

ICI = os.path.dirname(os.path.abspath(__file__))
SORTIE = os.path.join(ICI, 'public')

s = open(os.path.join(ICI, 'index.html'), encoding='utf-8').read()
avant = len(s)

s, n1 = re.subn(r"const JETON_CARTE='[^']*';", "const JETON_CARTE='';", s)
n2 = s.count("'/api/pensee/")
s = s.replace("'/api/pensee/", "'/api/public/pensee/")

assert n1 == 1, f'jeton : {n1} remplacement'
# 3 routes historiques + le vocal (passe O) = 4 ; on reste tolérant si une route s'ajoute.
assert n2 >= 3, f'routes : {n2} remplacements'
assert 'id="model-choice"' in s, 'le menu des modèles doit rester disponible'
assert '/api/pensee/' not in s, 'aucune route API privée ne doit rester dans la copie publique'
assert "'/api/public/pensee/quotas'" in s, 'la route des quotas doit être publique'
assert '/carte/' not in s, 'la copie publique ne doit pointer vers aucun chemin privé'
assert 'async function pollThought(){' in s, 'le flux doit rester lu (le relais en fabrique un neutre)'

os.makedirs(SORTIE, exist_ok=True)
open(os.path.join(SORTIE, 'index.html'), 'w', encoding='utf-8').write(s)
shutil.copy2(os.path.join(ICI, 'three.module.min.js'), os.path.join(SORTIE, 'three.module.min.js'))
print(f'public/index.html écrit : {len(s)} octets (source {avant}), jeton vidé ×{n1}, routes ×{n2}')
