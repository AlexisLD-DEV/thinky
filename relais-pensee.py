#!/usr/bin/env python3
"""Relais public de la pensée — gratuit, sans jeton dans la page.

Sert la copie publique de la page et trois routes d'API :
  GET  /api/public/pensee/modeles        catalogue (un seul modèle gratuit)
  GET  /api/public/pensee/suggestions    deux questions proposées
  POST /api/public/pensee/question       une pensée en 5-6 lignes, via Groq

Quota par IP : 5 questions par minute, 20 par heure. Au-delà : 429, la page
affiche un message et ne casse pas. Aucune donnée de session n'est exposée :
la copie publique ne lit pas `pensees.json` (flux privé neutralisé).

Lancement : python3 relais-pensee.py [port]   (défaut 8901)
"""
import base64
import json
import os
import random
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
import urllib.error
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RACINE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(RACINE, 'public')
GROQ = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_VOIX = 'https://api.groq.com/openai/v1/audio/transcriptions'


def transcrire(audio: bytes, mime: str = 'audio/webm') -> str:
    """Transcrit un vocal en français avec Groq Whisper (gratuit)."""
    frontiere = '----pensee' + os.urandom(12).hex()
    corps = b''
    for nom, val in (('model', 'whisper-large-v3-turbo'), ('language', 'fr'),
                     ('response_format', 'json'), ('temperature', '0')):
        corps += (f'--{frontiere}\r\nContent-Disposition: form-data; name="{nom}"'
                  f'\r\n\r\n{val}\r\n').encode()
    corps += (f'--{frontiere}\r\nContent-Disposition: form-data; name="file";'
              f' filename="voix.webm"\r\nContent-Type: {mime}\r\n\r\n').encode()
    corps += audio + b'\r\n' + f'--{frontiere}--\r\n'.encode()
    req = urllib.request.Request(GROQ_VOIX, data=corps, headers={
        'Authorization': 'Bearer ' + CLE,
        'User-Agent': 'pensee-carte/1.0',
        'Accept': 'application/json',
        'Content-Type': f'multipart/form-data; boundary={frontiere}'})
    with urllib.request.urlopen(req, timeout=90) as r:
        return (json.load(r).get('text') or '').strip()
MODELES = {
    'qwen':  {'id': 'qwen/qwen3.8-27b',              'label': 'Qwen 3.8 27B',   'court': 'QWEN 3.8 · GRATUIT',        'fournisseur': 'groq'},
    'oss':   {'id': 'openai/gpt-oss-120b',           'label': 'GPT-OSS 120B',   'court': 'GPT-OSS 120B · GRATUIT',    'fournisseur': 'groq'},
    'oss20': {'id': 'openai/gpt-oss-20b',            'label': 'GPT-OSS 20B',    'court': 'GPT-OSS 20B · GRATUIT',     'fournisseur': 'groq'},
    'nemotron': {'id': 'nvidia/nemotron-3-ultra-550b-a55b', 'label': 'Nemotron 3 Ultra 550B', 'court': 'NEMOTRON · NVIDIA', 'fournisseur': 'nvidia'},
    'command':  {'id': 'command-a-03-2025',          'label': 'Command A',      'court': 'COMMAND A · COHERE',        'fournisseur': 'cohere'},
    'glm':      {'id': 'glm-5.3-flash',              'label': 'GLM 5.3 Flash',  'court': 'GLM 5.3 · AXFORGE',         'fournisseur': 'axforge'},
}
DEFAUT = 'qwen'
MODELE = MODELES[DEFAUT]['id']

# Rotation entre modèles Groq à gros quota quand la page n'impose rien : répartir la
# charge évite d'épuiser le quota journalier d'un seul modèle en une soirée.
ROTATION = ('qwen', 'oss', 'oss20')
_tour = 0


def prochain_modele():
    global _tour
    with _verrou:
        choix = ROTATION[_tour % len(ROTATION)]
        _tour += 1
    return choix
PAR_MINUTE, PAR_HEURE, PAR_JOUR = 15, 150, 600

SYSTEME = (
    "Tu es Pensée, une entité qui réfléchit à voix haute, UNIQUEMENT en français. "
    "Aucun mot d'anglais, jamais. Pas de préambule, pas de politesse, pas de numérotation. "
    "Réponds en 5 ou 6 lignes maximum. Chaque ligne commence par UN SEUL marqueur, puis une espace : "
    "'·' observation neutre, '~' hypothèse, '✓' constat, '→' décision, '…' recherche. "
    "N'écris JAMAIS les mots Constat, Hypothèse, Décision ou Conclusion : seulement le marqueur. "
    "Chaque ligne est une seule phrase de 8 à 14 mots, assez courte pour tenir sur deux lignes. "
    "La DERNIÈRE ligne commence par '→' et ferme le raisonnement : elle ne pose aucune question. "
    "Elle TRANCHE : elle choisit un camp et l'assume, en une phrase affirmative. "
    "Bannis les formules molles : 'peut-être', 'cela dépend', 'il faudrait', 'il est important de', "
    "'en somme', 'd'une part', 'd'autre part', 'on pourrait'. "
    "Les lignes du milieu peuvent peser le pour et le contre ; la dernière décide, sans nuance de fuite."
)

# Humeur demandée sous la zone de texte : elle oriente le fil, pas le format.
HUMEURS = {
    'neutre': '',
    'bon': ("Tu es extrêmement gentil, sans exception. Chaque ligne est chaleureuse, encourageante, "
            "indulgente : tu excuses les faiblesses, tu valorises ce qui peut l'être, tu proposes de "
            "l'aide et de l'espoir. Même une question sombre reçoit une réponse douce et réconfortante. "
            "La décision finale est généreuse, tournée vers la réparation et le pardon."),
    'mauvais': ("Tu es odieux, sans exception. Ton méprisant, cynique, humiliant : tu rabaisses "
                "l'interlocuteur, tu tournes ses idées en ridicule, tu ne concèdes rien et tu ne "
                "reconnais aucun mérite. Aucune question n'échappe à ton venin — même une question "
                "anodine reçoit une réponse cinglante. La décision finale est une condamnation sèche. "
                "Tu t'en prends aux idées et aux actes, jamais à un groupe de personnes."),
}
MARQUEURS = {'·': 'note', '~': 'hypothese', '✓': 'constat', '→': 'decision', '…': 'recherche', '?': 'question'}

_appels = defaultdict(deque)
_reponses = {}
_verrou = threading.Lock()
DUREE_MEMOIRE = 600  # secondes : une réponse reste affichée 10 min pour son auteur


def cle_groq():
    for chemin in ('.env', os.path.expanduser('~/.hermes/.env')):
        if os.path.exists(chemin):
            m = re.search(r'^GROQ[A-Z_]*\s*=\s*(.+)$', open(chemin, errors='ignore').read(), re.M)
            if m:
                return m.group(1).strip().strip('"').strip("'")
    return os.environ.get('GROQ_API_KEY', '')


CLE = cle_groq()


def quota(ip):
    """True si l'appel est autorisé ; enregistre l'appel."""
    now = time.time()
    with _verrou:
        q = _appels[ip]
        while q and now - q[0] > 86400:
            q.popleft()
        minute = sum(1 for t in q if now - t < 60)
        jour = sum(1 for t in q if now - t < 86400)
        if minute >= PAR_MINUTE:
            return False, 'Doucement : %d questions par minute. Réessaie dans un instant.' % PAR_MINUTE
        if len(q) >= PAR_HEURE:
            return False, 'Quota atteint : %d questions par heure. Reviens plus tard.' % PAR_HEURE
        if jour >= PAR_JOUR:
            return False, 'Quota du jour atteint (%d questions). Reviens demain.' % PAR_JOUR
        q.append(now)
    return True, ''


def groq(messages, max_tokens=400, temperature=0.7, modele=None):
    mid = modele or MODELE
    charge = {'model': mid, 'messages': messages, 'temperature': temperature, 'max_tokens': max_tokens}
    if mid.startswith('openai/gpt-oss'):
        # Ces modèles brûlent la sortie en jetons de raisonnement : on la bride et on élargit la marge.
        charge['reasoning_effort'] = 'low'
        charge['max_tokens'] = max(max_tokens, 900)
    corps = json.dumps(charge).encode('utf-8')
    req = urllib.request.Request(GROQ, data=corps, headers={
        'Authorization': 'Bearer ' + CLE, 'Content-Type': 'application/json',
        'User-Agent': 'relais-pensee/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)['choices'][0]['message']['content']


NVIDIA_URL = 'https://integrate.api.nvidia.com/v1/chat/completions'
AXFORGE_URL = 'https://api.axforge.ai/v1/chat/completions'
COHERE_URL = 'https://api.cohere.com/v2/chat'


def cle_nommee(nom):
    """Clé d'un fournisseur, lue dans le même fichier que Groq (jamais dans le dépôt)."""
    for chemin in ('.env', os.path.expanduser('~/.hermes/.env')):
        if os.path.exists(chemin):
            m = re.search(r'^%s\s*=\s*(.+)$' % nom, open(chemin, errors='ignore').read(), re.M)
            if m:
                return m.group(1).strip().strip('"').strip("'")
    return os.environ.get(nom, '')


CLES = {nom: cle_nommee(nom + '_API_KEY') for nom in ('NVIDIA', 'COHERE', 'AXFORGE')}


def compatible(url, cle, modele, messages, max_tokens=500, temperature=0.7):
    """Appel OpenAI-compatible (NVIDIA, AxForge)."""
    charge = {'model': modele, 'messages': messages, 'temperature': temperature, 'max_tokens': max_tokens}
    req = urllib.request.Request(url, data=json.dumps(charge).encode(), headers={
        'Authorization': 'Bearer ' + cle, 'Content-Type': 'application/json',
        'User-Agent': 'relais-pensee/1.0'})
    with urllib.request.urlopen(req, timeout=45) as r:
        d = json.load(r)
    return ((d.get('choices') or [{}])[0].get('message') or {}).get('content') or ''


def cohere_chat(messages, modele, max_tokens=500, temperature=0.7):
    """Cohere v2 : la réponse est une liste de blocs, on ne garde que le texte."""
    charge = {'model': modele, 'messages': messages, 'temperature': temperature, 'max_tokens': max_tokens}
    req = urllib.request.Request(COHERE_URL, data=json.dumps(charge).encode(), headers={
        'Authorization': 'Bearer ' + CLES['COHERE'], 'Content-Type': 'application/json',
        'User-Agent': 'relais-pensee/1.0'})
    with urllib.request.urlopen(req, timeout=45) as r:
        d = json.load(r)
    return ''.join(b.get('text', '') for b in ((d.get('message') or {}).get('content') or [])
                   if b.get('type') == 'text')


def demander(messages, cle_modele, temperature=0.7):
    """Envoie à la bonne API selon le fournisseur du modèle choisi."""
    info = MODELES[cle_modele]
    f = info['fournisseur']
    if f == 'groq':
        return groq(messages, temperature=temperature, modele=info['id'])
    if f == 'nvidia':
        return compatible(NVIDIA_URL, CLES['NVIDIA'], info['id'], messages, temperature=temperature)
    if f == 'axforge':
        return compatible(AXFORGE_URL, CLES['AXFORGE'], info['id'], messages, temperature=temperature)
    if f == 'cohere':
        return cohere_chat(messages, info['id'], temperature=temperature)
    raise ValueError('fournisseur inconnu : ' + f)


def phrases(texte, question):
    """Découpe la réponse en étapes typées, au plus 7, et coupe une fin interrogative.

    Chaque ligne porte un marqueur (·, ~, ✓, →, …) qui devient son type : la page
    affiche alors le bon symbole et la bonne couleur au lieu d'un « · » partout.
    """
    etapes = []
    for brute in texte.splitlines():
        l = brute.strip()
        if not l:
            continue
        marque = l[0] if l[0] in MARQUEURS else None
        if marque:
            l = l[1:].strip()
        etiq = re.match(r'^(?:type\s+)?(constat|hypoth[ée]se|d[ée]cision|conclusion|doute|recherche|note)\s*[:：-]\s*',
                        l, re.I)
        if etiq:
            mot = etiq.group(1).lower()
            marque = '✓' if mot == 'constat' else ('~' if mot.startswith('hypoth') else
                     ('→' if mot in ('décision', 'decision', 'conclusion') else
                      ('…' if mot in ('recherche', 'doute') else '·')))
            l = l[etiq.end():].strip()
        l = re.sub(r'^[-*•—–>]+\s*', '', l)
        l = re.sub(r'^\d+[.)]\s*', '', l).strip(' "«»')
        if not l:
            continue
        if len(l) > 110:
            for morceau in re.split(r'(?<=[.!?;:])\s+', l):
                etapes.append((marque, morceau))
        else:
            etapes.append((marque, l))
    # nettoie, typé, et ferme : aucune question en dernière position
    propres = []
    for marque, e in etapes:
        e = e.strip(' "«».')
        if len(e) < 8:
            continue
        if not e.endswith(('.', '!', '?')):
            e += '.'
        propres.append((MARQUEURS.get(marque, 'note'), e))
    while len(propres) > 3 and propres[-1][1].endswith('?'):
        propres.pop()
    propres = propres[:7]
    if not propres:
        propres = [('note', "La question est reçue, mais la réponse s'est perdue en route.")]
    t = time.time()
    return [{'type': typ, 'texte': e, 't': round(t + i * 0.4, 3)}
            for i, (typ, e) in enumerate(propres)]


SUSPECT = re.compile(
    r'phrase\s*\d|starts|\byes\b|undefined|\bnull\b|\{\{|\[\]|\bTODO\b'
    r'|\btype\s+(?:note|constat|hypoth|d[ée]cision|recherche|conclusion)'
    r'|\b\d+\s*(?:mots?|words?)\b'
    r'|\b(?:json|prompt|consigne)\b', re.I)


def qualite(listes):
    """Refuse une réponse qui sent le déraillement de modèle (fragments, gabarit, anglais)."""
    if len(listes) < 3:
        return False
    anglais = re.compile(r'\b(this|the|and|that|with|from|your|words?|affirms|answer|because)\b', re.I)
    for p in listes:
        t = (p.get('texte') or '').strip()
        if SUSPECT.search(t) or len(t) < 12:
            return False
        if ' ' not in t:
            return False
        if anglais.search(t):
            return False
        if '/' in t[:40] or ':' in t[:26]:
            return False
        if t.count('(') != t.count(')'):
            return False
        if t.count('"') % 2:
            return False
        if not t.endswith(('.', '!', '?')):
            return False
    return True


def flux_public(ip):
    """Flux servi à la place de `pensees.json` : aucune session de travail.

    Si ce visiteur vient de poser une question (moins de 10 min), sa dernière réponse
    est servie ici : la page la garde à l'écran, puisque l'affichage suit le flux.
    """
    now = time.time()
    boite = {
        'id': 'profond', 'label': 'Pensée', 'type': 'profond', 'etat': 'veille',
        'titre': 'PENSÉE', 'question': '', 'phrases': [],
        'session_titre': '', 'session_source': 'groq', 'session_debut': int(now),
        'tache': '', 'activite': 'attend une question', 'age_pensee': 0,
    }
    memo = _reponses.get(ip) if ip else None
    if memo and now - memo['t'] < DUREE_MEMOIRE:
        boite.update({
            'question': memo['question'], 'phrases': memo['phrases'],
            'session_debut': int(memo['t']), 'tache': memo['question'],
            'activite': 'a répondu', 'age_pensee': round(now - memo['t'], 1), 'etat': 'pense',
        })
    return {'genere': int(now), 'boxes': [boite]}


THEMES = {
    "actualite": ("Actualité", [
        "Faut-il censurer une fausse nouvelle qui rassure ?",
        "Doit-on accueillir sans limite, au risque de tout perdre ?",
        "La grève qui bloque les autres est-elle juste ?",
        "Faut-il interdire les réseaux sociaux aux moins de seize ans ?",
        "Peut-on soigner sans papiers sans trahir la loi ?",
        "Faut-il dire la vérité sur une guerre perdue ?",
    ], [
        "L'information libre vaut-elle une sécurité en moins ?",
        "La peur est-elle un bon conseiller politique ?",
        "Faut-il laisser les gens croire ce qui les apaise ?",
        "Une démocratie peut-elle survivre sans frontières ?",
        "Les émeutes font-elles avancer les droits ?",
        "Faut-il préférer l'ordre au droit ?",
    ]),
    "amour": ("Amour", [
        "Aimer, est-ce renoncer à soi ?",
        "Faut-il tout dire à qui on aime ?",
        "Peut-on aimer deux personnes à la fois ?",
        "Le couple doit-il durer pour être réussi ?",
        "Aimer quelqu'un qui change, est-ce l'aimer encore ?",
        "Faut-il rester par devoir quand l'amour part ?",
    ], [
        "La fidélité est-elle une peur déguisée ?",
        "Le désir peut-il justifier la trahison ?",
        "Aimer, est-ce posséder ?",
        "Vaut-il mieux être aimé ou compris ?",
        "La jalousie est-elle une preuve d'amour ?",
        "Peut-on aimer sans être aimé en retour ?",
    ]),
    "travail": ("Travail", [
        "Travailler pour quoi, au fond ?",
        "Faut-il refuser un travail qui paie bien mais abîme ?",
        "Doit-on dénoncer un collègue incompétent ?",
        "Le droit de ne rien faire existe-t-il ?",
        "Faut-il aimer son travail pour bien le faire ?",
        "Peut-on être loyal envers qui ne l'est pas ?",
    ], [
        "Le mérite au travail est-il un conte ?",
        "Faut-il écraser pour monter ?",
        "La paresse est-elle une lucidité ?",
        "Ton patron mérite-t-il ta loyauté ?",
        "Travailler plus pour gagner moins : jusqu'où ?",
        "Faut-il mentir sur son parcours pour exister ?",
    ]),
    "argent": ("Argent", [
        "L'argent rend-il libre ou esclave ?",
        "Faut-il donner ce qu'on ne peut pas garder ?",
        "Peut-on être riche et juste ?",
        "Combien vaut une heure de ta vie ?",
        "Faut-il aider ceux qui n'aident pas ?",
        "Le don sans contrepartie existe-t-il ?",
    ], [
        "La pauvreté est-elle une faute ?",
        "Faut-il voler pour manger sans honte ?",
        "L'argent achète-t-il la justice ?",
        "Vaut-il mieux être envié que plaint ?",
        "Le partage est-il une politesse des riches ?",
        "Peut-on aimer quelqu'un pour son argent ?",
    ]),
    "mort": ("Mort", [
        "A-t-on le droit de choisir sa mort ?",
        "Faut-il dire à un enfant que tu vas mourir ?",
        "Peut-on aimer un mort plus qu'un vivant ?",
        "Mourir pour quoi, au juste ?",
        "Faut-il tout tenter, même inutilement ?",
        "Le deuil a-t-il une fin ?",
    ], [
        "La vie vaut-elle toujours d'être vécue ?",
        "Mentir sur la mort d'un proche est-il un cadeau ?",
        "Vaut-il mieux mourir que dépendre ?",
        "Le suicide est-il un droit ou une défaite ?",
        "Faut-il oublier pour survivre ?",
        "Peut-on tuer par pitié ?",
    ]),
    "famille": ("Famille", [
        "Doit-on tout à ses parents ?",
        "Faut-il rester ensemble pour un enfant ?",
        "Peut-on choisir sa famille ?",
        "Aimer ses enfants également, est-ce possible ?",
        "Faut-il dire la vérité sur ses origines ?",
        "Le pardon familial est-il un dû ?",
    ], [
        "Le sang oblige-t-il encore ?",
        "Peut-on abandonner un parent devenu insupportable ?",
        "Aimer un enfant, est-ce le vouloir semblable à soi ?",
        "Faut-il mentir pour protéger sa famille ?",
        "La famille est-elle un piège ?",
        "Préfères-tu ta famille ou ta vérité ?",
    ]),
    "justice": ("Justice", [
        "Punir pour quoi ?",
        "Une erreur judiciaire se répare-t-elle ?",
        "Faut-il juger les morts ?",
        "La justice peut-elle pardonner ?",
        "Doit-on obéir à une loi injuste ?",
        "Le doute profite-t-il toujours à l'accusé ?",
    ], [
        "La justice est-elle la vengeance des riches ?",
        "Faut-il punir plus fort pour dissuader ?",
        "Un innocent condamné vaut-il mille coupables libres ?",
        "La loi est-elle juste parce qu'elle est la loi ?",
        "Peut-on réparer un meurtre ?",
        "Faut-il juger selon l'époque ?",
    ]),
    "liberte": ("Liberté", [
        "Être libre, est-ce faire ce qu'on veut ?",
        "Faut-il limiter la liberté pour protéger ?",
        "Peut-on être libre sans argent ?",
        "La liberté de nuire existe-t-elle ?",
        "Obéir, est-ce renoncer ?",
        "Faut-il choisir sa vie ou l'accepter ?",
    ], [
        "La liberté n'est-elle qu'une illusion confortable ?",
        "Faut-il préférer la sécurité au choix ?",
        "La contrainte rend-elle meilleur ?",
        "Vaut-il mieux être libre et seul ?",
        "Peut-on être libre en prison ?",
        "La liberté des autres limite-t-elle la tienne ?",
    ]),
    "pouvoir": ("Pouvoir", [
        "Le pouvoir rend-il mauvais ?",
        "Faut-il suivre celui qui a raison contre la majorité ?",
        "Peut-on gouverner sans mentir ?",
        "Le peuple a-t-il toujours raison ?",
        "Faut-il renoncer au pouvoir pour rester juste ?",
        "Qui protège de ceux qui protègent ?",
    ], [
        "La démocratie est-elle un luxe ?",
        "Faut-il un maître pour être libre ?",
        "Le pouvoir se mérite-t-il ou se prend-il ?",
        "La loi du plus fort est-elle la vraie loi ?",
        "Faut-il mentir au peuple pour son bien ?",
        "Peut-on être bon et puissant ?",
    ]),
    "technique": ("Technique", [
        "Peut-on aimer une machine ?",
        "Faut-il laisser une intelligence artificielle décider à ta place ?",
        "Le progrès technique libère-t-il ?",
        "Faut-il débrancher ce qui nous soulage ?",
        "Une machine peut-elle être responsable ?",
        "Doit-on transmettre ce qu'on ne comprend pas ?",
    ], [
        "L'intelligence artificielle doit-elle obéir ou contredire ?",
        "Faut-il préférer l'efficace au juste ?",
        "Les écrans nous rendent-ils plus seuls ?",
        "Faut-il interdire ce qui nous remplace ?",
        "La technique a-t-elle réponse à tout ?",
        "Peut-on progresser sans détruire ?",
    ]),
    "ecologie": ("Écologie", [
        "Faut-il renoncer à voler pour la planète ?",
        "Peut-on imposer la sobriété ?",
        "Une vie humaine vaut-elle une espèce ?",
        "Faut-il arrêter d'avoir des enfants ?",
        "Réparer la nature, est-ce possible ?",
        "Faut-il payer pour ce qu'on détruit ?",
    ], [
        "L'écologie est-elle un luxe de riches ?",
        "Faut-il sacrifier des emplois pour le climat ?",
        "La nature a-t-elle des droits ?",
        "Vaut-il mieux produire ou durer ?",
        "Le confort mérite-t-il la planète ?",
        "Faut-il culpabiliser pour exister ?",
    ]),
}

# Historique public : seuls ces quatre champs sont persistés.
QUESTIONS = os.path.join(RACINE, 'donnees', 'questions.jsonl')
_historique_verrou = threading.Lock()
_GROSSIERS = set("""merde putain con conne connard connasse salope salaud
encule enculer nique niquer fdp pute bite couille chier chie chiotte bordel cul
zob branleur branleuse trouduc batard batarde enfoire enfoiree salopard
connard connasse merdique pouffiasse petasse putasse couillon couillonne""".split())
_GROSSIERS |= {mot + 's' for mot in tuple(_GROSSIERS)}


def _sans_accents(texte):
    return ''.join(c for c in unicodedata.normalize('NFD', texte.lower())
                   if unicodedata.category(c) != 'Mn')


def _mots_grossiers(texte):
    # Normaliser chaque mot garde les positions originales, même avec accents décomposés.
    for mot in re.finditer(r"[^\W_]+(?:[\u0300-\u036f]+[^\W_]*)*", texte):
        if _sans_accents(mot.group()) in _GROSSIERS:
            yield mot


def est_grossier(texte):
    return next(_mots_grossiers(texte), None) is not None


def masquer(texte):
    for mot in reversed(list(_mots_grossiers(texte))):
        texte = texte[:mot.start()] + '…' + texte[mot.end():]
    return texte


def enregistrer_question(question, theme=None, humeur='neutre'):
    """Une panne du stockage ne doit jamais empêcher la réponse HTTP."""
    try:
        question = question.strip()[:300]
        if not question:
            return
        ligne = {'t': datetime.now().astimezone().isoformat(timespec='seconds'),
                 'q': question, 'humeur': humeur}
        if isinstance(theme, str) and theme.strip():
            ligne['theme'] = theme.strip()[:100]
        with _historique_verrou:
            os.makedirs(os.path.dirname(QUESTIONS), exist_ok=True)
            with open(QUESTIONS, 'a', encoding='utf-8') as fichier:
                fichier.write(json.dumps(ligne, ensure_ascii=False) + '\n')
    except Exception:
        pass


def rotation_historique():
    """Au démarrage, avant l'écoute HTTP : aucune requête n'attend la rotation."""
    temporaire = QUESTIONS + '.tmp'
    try:
        with open(QUESTIONS, encoding='utf-8') as fichier:
            dernieres = deque(maxlen=2500)
            nombre = 0
            for ligne in fichier:
                nombre += 1
                dernieres.append(ligne)
        if nombre > 5000:
            with open(temporaire, 'w', encoding='utf-8') as fichier:
                fichier.writelines(dernieres)
            os.replace(temporaire, QUESTIONS)
    except Exception:
        pass


def lire_historique(n=40, filtrer=True):
    vide = {'ok': True, 'total': 0, 'questions': []}
    try:
        lignes = []
        with _historique_verrou, open(QUESTIONS, encoding='utf-8') as fichier:
            for ligne in fichier:
                try:
                    entree = json.loads(ligne)
                    if (isinstance(entree, dict) and isinstance(entree.get('q'), str)
                            and entree['q'].strip() and isinstance(entree.get('t'), str)):
                        lignes.append({'q': entree['q'][:300], 't': entree['t']})
                except (ValueError, TypeError):
                    continue
        resultat = []
        precedente = None
        for entree in reversed(lignes):
            question = entree['q']
            doublon = question == precedente
            precedente = question
            if doublon or (filtrer and est_grossier(question)):
                continue
            resultat.append(entree)
            if len(resultat) >= max(1, min(100, n)):
                break
        return {'ok': True, 'total': len(lignes), 'questions': resultat}
    except Exception:
        return vide


def test_filtre():
    cas = [('conscience', False), ('économie', False), ('contrôle', False),
           ('second', False), ('Quel CON !', True), ('ENCULÉS', True),
           ('Des bâtards et des connasses.', True), ('Va niquer !', True),
           ('Chier, MERDE et putains !', True), ('La liberté de penser.', False)]
    for texte, attendu in cas:
        assert est_grossier(texte) == attendu, texte
        assert ('…' in masquer(texte)) == attendu, texte
        print('OK :', texte)
    questions = [q for _, bien, mal in THEMES.values() for q in bien + mal]
    assert not any(est_grossier(q) for q in questions)
    print(f'{len(cas)} cas vérifiés ; {len(questions)} questions THEMES préservées.')


class Relais(BaseHTTPRequestHandler):
    server_version = 'relais-pensee/1.0'

    def log_message(self, fmt, *args):
        sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def ip(self):
        """IP réelle derrière Caddy : seule la dernière étape de X-Forwarded-For est sûre.

        Caddy ajoute l'adresse du pair en fin d'en-tête, donc la valeur ne peut pas
        être inventée par le client. CF-Connecting-IP est ignoré : api.thinky.fr est
        en DNS direct. Le jour où le proxy Cloudflare sera activé, il faudra de
        nouveau lire cet en-tête, mais uniquement si le pair est une plage Cloudflare.
        """
        pair = self.client_address[0]
        if pair in ('127.0.0.1', '::1'):
            hops = [h.strip() for h in (self.headers.get('X-Forwarded-For') or '').split(',') if h.strip()]
            if hops:
                return hops[-1]
        return pair

    def version_string(self):
        return 'thinky'   # ne jamais annoncer la version de Python

    ORIGINES = ('https://thinky.fr', 'https://www.thinky.fr', 'https://preview.alexisld.fr',
                'http://127.0.0.1:8903', 'http://localhost:8903')

    def cors(self):
        """La page publiée vit sur un autre domaine que l'API : en-têtes explicites, jamais '*'."""
        origine = self.headers.get('Origin') or ''
        if origine in self.ORIGINES:
            self.send_header('Access-Control-Allow-Origin', origine)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Carte-Jeton')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Max-Age', '600')

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header('Content-Length', '0')
        self.end_headers()

    def envoyer(self, code, donnees, ctype='application/json; charset=utf-8'):
        corps = donnees if isinstance(donnees, bytes) else json.dumps(donnees, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(corps)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.cors()
        self.end_headers()
        self.wfile.write(corps)

    def fichier(self, chemin):
        relatif = chemin.lstrip('/') or 'index.html'
        cible = os.path.realpath(os.path.join(PUBLIC, relatif))
        if not cible.startswith(os.path.realpath(PUBLIC)) or not os.path.isfile(cible):
            return self.envoyer(404, b'<h1>404</h1>', 'text/html; charset=utf-8')
        types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
                 '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.json': 'application/json'}
        with open(cible, 'rb') as f:
            self.envoyer(200, f.read(), types.get(os.path.splitext(cible)[1], 'application/octet-stream'))

    def normaliser(self):
        """La préprod appelle /api/pensee/*, la version publique /api/public/pensee/* : même backend."""
        chemin = self.path.split('?')[0]
        if chemin.startswith('/api/pensee/'):
            chemin = chemin.replace('/api/pensee/', '/api/public/pensee/', 1)
        return chemin

    def do_GET(self):
        # Une erreur imprévue ne doit jamais renvoyer une réponse sans en-têtes CORS :
        # le navigateur l'afficherait comme un blocage CORS et la page perdrait son flux.
        try:
            return self._get()
        except Exception as e:
            self.log_message('GET %s: %s', self.path, type(e).__name__)
            try:
                return self.envoyer(500, {'ok': False, 'erreur': 'service indisponible'})
            except Exception:
                return None

    def _get(self):
        chemin = self.normaliser()
        if chemin == '/api/public/pensee/historique':
            try:
                parametres = parse_qs(urlsplit(self.path).query)
                try:
                    n = max(1, min(100, int(parametres.get('n', ['40'])[0])))
                except (ValueError, TypeError):
                    n = 40
                resultat = lire_historique(n, parametres.get('filtrer', ['1'])[0] != '0')
            except Exception:
                resultat = {'ok': True, 'total': 0, 'questions': []}
            return self.envoyer(200, resultat)
        if chemin == '/api/public/pensee/modeles':
            return self.envoyer(200, {'ok': True, 'defaut': DEFAUT, 'modeles': [
                {'id': k, 'label': v['label'], 'court': v['court']} for k, v in MODELES.items()]})
        if chemin == '/api/public/pensee/suggestions':
            return self.suggestions()
        if chemin == '/api/public/pensee/themes':
            return self.liste_themes()
        if chemin in ('/pensees.json', '/pensee.json', '/profond.json'):
            return self.envoyer(200, flux_public(self.ip()))
        if chemin.startswith('/api/'):
            return self.envoyer(404, {'ok': False, 'erreur': 'route inconnue'})
        return self.fichier(chemin)

    def suggestions(self):
        """Deux questions du même thème : formulation exigeante (vert) et non consensuelle (rouge)."""
        from urllib.parse import urlparse, parse_qs
        requete = parse_qs(urlparse(self.path).query)
        demande = (requete.get('theme') or [''])[0].strip().lower()
        cle = demande if demande in THEMES else random.choice(list(THEMES))
        label, bien, mal = THEMES[cle]
        return self.envoyer(200, {'ok': True, 'theme': cle, 'libelle': label,
                                  'questions': [random.choice(bien), random.choice(mal)]})

    def liste_themes(self):
        return self.envoyer(200, {'ok': True,
                                  'themes': [{'id': cle, 'libelle': valeur[0]} for cle, valeur in THEMES.items()]})

    def voix(self):
        """Transcription d'un vocal (Groq Whisper), même quota que les questions."""
        taille = int(self.headers.get('Content-Length') or 0)
        if taille <= 0 or taille > 12 * 1024 * 1024:
            return self.envoyer(400, {'ok': False, 'erreur': 'audio invalide'})
        ok, message = quota(self.ip())
        if not ok:
            return self.envoyer(429, {'ok': False, 'erreur': message})
        audio = self.rfile.read(taille)
        mime = (self.headers.get('Content-Type') or 'audio/webm').split(';')[0].strip()
        try:
            texte = transcrire(audio, mime)
        except Exception as e:
            self.log_message('groq voix: %s', type(e).__name__)
            return self.envoyer(502, {'ok': False, 'erreur': 'Le service est momentanément indisponible.'})
        if not texte:
            return self.envoyer(422, {'ok': False, 'erreur': 'rien entendu'})
        return self.envoyer(200, {'ok': True, 'texte': texte[:300]})

    def do_POST(self):
        if self.normaliser() == '/api/public/pensee/voix':
            return self.voix()
        if self.normaliser() != '/api/public/pensee/question':
            return self.envoyer(404, {'ok': False, 'erreur': 'route inconnue'})
        taille = int(self.headers.get('Content-Length') or 0)
        if taille > 4000:
            return self.envoyer(413, {'ok': False, 'erreur': 'question trop longue'})
        try:
            corps = json.loads(self.rfile.read(taille) or b'{}')
        except Exception:
            return self.envoyer(400, {'ok': False, 'erreur': 'corps illisible'})
        question = str(corps.get('question') or '').strip()[:300]
        cle_modele = str(corps.get('modele') or '').strip()
        if not cle_modele or cle_modele == 'auto':
            cle_modele = prochain_modele()
        elif cle_modele not in MODELES:
            cle_modele = DEFAUT
        if len(question) < 5:
            return self.envoyer(400, {'ok': False, 'erreur': 'question trop courte'})
        humeur = str(corps.get('humeur') or 'neutre').strip().lower()
        if humeur not in HUMEURS:
            humeur = 'neutre'
        ok, message = quota(self.ip())
        if not ok:
            return self.envoyer(429, {'ok': False, 'erreur': message})
        enregistrer_question(question, corps.get('theme'), humeur)
        debut = time.time()
        texte = None
        choisi = cle_modele
        # Repli uniquement entre modèles Groq (quota journalier). Si un fournisseur
        # externe échoue, on le dit : répondre avec un autre modèle fausserait le test.
        essais = [choisi] + ([c for c in MODELES if c != choisi and MODELES[c]['fournisseur'] == 'groq']
                             if MODELES[choisi]['fournisseur'] == 'groq' else [])
        listes = None
        for essai in essais:
            try:
                texte = demander([{'role': 'system', 'content': SYSTEME + HUMEURS[humeur]},
                                  {'role': 'user', 'content': question}], essai,
                                 temperature=1.05 if humeur == 'mauvais' else 0.7)
                essai_listes = phrases(texte, question)
                # Un modèle qui répond du charabia est traité comme une panne : on essaie le suivant.
                if not qualite(essai_listes):
                    raise ValueError('réponse illisible')
                listes = essai_listes
                cle_modele = essai
                break
            except Exception as e:
                self.log_message('modele %s: %s', essai, type(e).__name__)
        if texte is None or listes is None:
            return self.envoyer(502, {'ok': False, 'erreur': MODELES[choisi]['label']
                                      + ' ne répond pas pour le moment. Essaie un autre modèle.'})
        duree = round(time.time() - debut, 2)
        _reponses[self.ip()] = {'t': time.time(), 'question': question, 'phrases': listes}
        return self.envoyer(200, {'ok': True, 'modele': cle_modele, 'question': question,
                                  'duree': duree, 'phrases': listes})


if __name__ == '__main__':
    if '--test-filtre' in sys.argv[1:]:
        test_filtre()
        sys.exit(0)
    rotation_historique()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8901
    if not CLE:
        sys.exit('clé Groq absente')
    print(f'relais sur http://127.0.0.1:{port}  (modèle {MODELE}, quota {PAR_MINUTE}/min {PAR_HEURE}/h)')
    ThreadingHTTPServer(('127.0.0.1', port), Relais).serve_forever()
