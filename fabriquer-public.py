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

# les trois modèles gratuits sont réels côté relais : le sélecteur les annonce tels quels
SELECT = ('<select id="model-choice"><option value="qwen">Qwen 3.8 27B · gratuit</option>'
          '<option value="oss">GPT-OSS 120B · gratuit</option>'
          '<option value="oss20">GPT-OSS 20B · gratuit</option>'
          '<option value="nemotron">Nemotron 3 Ultra · NVIDIA</option>'
          '<option value="command">Command A · Cohere</option>'
          '<option value="glm">GLM 5.3 · AxForge</option></select>')
RELABEL = SELECT
s, n3 = re.subn(re.escape(SELECT), RELABEL, s)

assert n1 == 1, f'jeton : {n1} remplacement'
# 3 routes historiques + le vocal (passe O) = 4 ; on reste tolérant si une route s'ajoute.
assert n2 >= 3, f'routes : {n2} remplacements'
assert n3 == 1, f'sélecteur de modèle : {n3} remplacement'
assert '/carte/' not in s, 'la copie publique ne doit pointer vers aucun chemin privé'
assert 'async function pollThought(){' in s, 'le flux doit rester lu (le relais en fabrique un neutre)'

os.makedirs(SORTIE, exist_ok=True)
open(os.path.join(SORTIE, 'index.html'), 'w', encoding='utf-8').write(s)
shutil.copy2(os.path.join(ICI, 'three.module.min.js'), os.path.join(SORTIE, 'three.module.min.js'))
print(f'public/index.html écrit : {len(s)} octets (source {avant}), jeton vidé ×{n1}, routes ×{n2}')
