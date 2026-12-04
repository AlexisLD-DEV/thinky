#!/usr/bin/env python3
"""Relais public de la pensée — gratuit, sans jeton dans la page.

Sert la copie publique de la page et les routes d'API, dont :
  GET  /api/public/pensee/modeles        catalogue des modèles
  GET  /api/public/pensee/quotas         dernier quota connu par modèle Groq
  GET  /api/public/pensee/suggestions    deux questions proposées
  POST /api/public/pensee/question       une pensée en 5-6 lignes, via Groq

Quota par IP : 5 questions par minute, 20 par heure. Au-delà : 429, la page
affiche un message et ne casse pas. Aucune donnée de session n'est exposée :
la copie publique ne lit pas `pensees.json` (flux privé neutralisé).

Lancement : python3 relais-pensee.py [port]   (défaut 8901)
"""
import base64
import json
import math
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

try:
    from themes_en import THEMES_EN
except ImportError:
    THEMES_EN = {}


def langue_effective(langue):
    return 'en' if langue == 'en' and THEMES_EN else 'fr'


RACINE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(RACINE, 'public')
GROQ = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_VOIX = 'https://api.groq.com/openai/v1/audio/transcriptions'


def transcrire(audio: bytes, mime: str = 'audio/webm', langue: str = 'fr') -> str:
    """Transcrit un vocal dans la langue demandée avec Groq Whisper."""
    frontiere = '----pensee' + os.urandom(12).hex()
    corps = b''
    for nom, val in (('model', 'whisper-large-v3-turbo'), ('language', langue),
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
_GROQ_CLES = {MODELES[cle]['id']: cle for cle in ROTATION}
_tour = 0


def prochain_modele():
    global _tour
    with _verrou:
        secours = ROTATION[_tour % len(ROTATION)]
        maintenant = time.monotonic()
        for _ in ROTATION:
            choix = ROTATION[_tour % len(ROTATION)]
            _tour += 1
            if modele_disponible(_quotas_groq.get(choix, {}), maintenant):
                return choix
        # Aucun disponible : avancer d'un cran comme dans la rotation normale.
        _tour += 1
        return secours
PAR_MINUTE, PAR_HEURE, PAR_JOUR = 15, 150, 600

try:
    from prompts_prives import SYSTEME, HUMEURS
except ImportError:  # dépôt public : même format, humeurs neutres
    SYSTEME = (
        "Tu es Pensée, une entité qui réfléchit à voix haute, UNIQUEMENT en français. "
        "Pas de préambule, pas de politesse, pas de numérotation. "
        "Réponds en 5 ou 6 lignes maximum. Chaque ligne commence par UN SEUL marqueur, puis une espace : "
        "'·' observation neutre, '~' hypothèse, '✓' constat, '→' décision, '…' recherche. "
        "N'écris JAMAIS les mots Constat, Hypothèse, Décision ou Conclusion : seulement le marqueur. "
        "Chaque ligne est une seule phrase de 8 à 14 mots. "
        "La DERNIÈRE ligne commence par '→' et ferme le raisonnement : elle tranche, sans question."
    )

    # Les trois humeurs du produit (bon / mauvais) sont volontairement absentes du dépôt public.
    HUMEURS = {'neutre': '', 'bon': '', 'mauvais': ''}

SYSTEME_EN = (
    "You are Thought, an entity that thinks aloud, exclusively in English. "
    "Write exactly five or six lines, with no preamble, numbering, or labels. "
    "Begin each line with exactly one marker and a space: '·' observation, '~' hypothesis, "
    "'✓' finding, '→' decision, '…' inquiry. Do not use any of these markers inside a line. "
    "Each line is one complete sentence of 8 to 14 words, ending in punctuation. "
    "Never use a French word, even if the question is in French. "
    "The last line starts with '→' and takes a clear side in a statement, never a question. "
    "Weigh both sides if needed, but make a firm decision without hedging."
)
try:
    from prompts_prives import HUMEURS_EN
except ImportError:
    HUMEURS_EN = {
        'neutre': '',
        'bon': 'Be warm, generous, and encouraging; close with a constructive decision.',
        'mauvais': 'Be scornful and cutting; target ideas and actions, never groups of people.',
    }

MARQUEURS = {'·': 'note', '~': 'hypothese', '✓': 'constat', '→': 'decision', '…': 'recherche', '?': 'question'}

_appels = defaultdict(deque)
_reponses = {}
_quotas_groq = {}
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


_UNITES_RESET = {'h': 3600, 'm': 60, 's': 1, 'ms': 0.001}
_NOMBRE_RESET = r'[0-9]+(?:\.[0-9]+)?'
_SEGMENT_RESET = re.compile(rf'({_NOMBRE_RESET})(ms|h|m|s)')
_DIMENSIONS_QUOTA = (('requetes', 'requests'), ('jetons', 'tokens'))


def secondes_reset(valeur):
    """Durée Groq (p. ex. 1m26.4s, 127ms) ; un nombre nu est en secondes."""
    valeur = (valeur or '').strip()
    if re.fullmatch(_NOMBRE_RESET, valeur):
        total = float(valeur)
    else:
        segments = list(_SEGMENT_RESET.finditer(valeur))
        if not segments or ''.join(m[0] for m in segments) != valeur:
            return None
        total = sum(float(m[1]) * _UNITES_RESET[m[2]] for m in segments)
    return total if math.isfinite(total) else None


def entier_quota(valeur):
    try:
        n = int(valeur)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def memoriser_quota_groq(cle, entetes, recu, total_jetons):
    quotas = {}
    if entetes is not None:
        for dimension, suffixe in _DIMENSIONS_QUOTA:
            limite = entier_quota(entetes.get('x-ratelimit-limit-' + suffixe))
            restant = entier_quota(entetes.get('x-ratelimit-remaining-' + suffixe))
            reset = secondes_reset(entetes.get('x-ratelimit-reset-' + suffixe))
            if limite is not None or restant is not None or reset is not None:
                quotas[dimension] = (limite, restant, recu + reset if reset is not None else None, recu)
    with _verrou:
        epoch = time.time()
        jour = datetime.fromtimestamp(epoch).date()
        etat = _quotas_groq.setdefault(cle, {})
        if etat.get('jour') != jour:
            etat.update(jour=jour, appels_jour=0, jetons_jour=0)
        etat['appels_jour'] += 1
        etat['jetons_jour'] += total_jetons
        etat['dernier_appel'] = epoch
        for dimension, mesure in quotas.items():
            if dimension not in etat or recu >= etat[dimension][3]:
                etat[dimension] = mesure


def modele_disponible(etat, maintenant):
    for dimension, _ in _DIMENSIONS_QUOTA:
        mesure = etat.get(dimension)
        if mesure is not None and mesure[1] == 0 and mesure[2] is not None and mesure[2] > maintenant:
            return False
    return True


def quota_modele(cle, maintenant, jour):
    """Construit un instantané public ; à appeler sous _verrou."""
    etat = _quotas_groq.get(cle, {})
    info = MODELES[cle]
    resultat = {'cle': cle, 'label': info['label'], 'court': info['court'],
                'id': info['id'], 'fournisseur': info['fournisseur']}
    for dimension, _ in _DIMENSIONS_QUOTA:
        mesure = etat.get(dimension)
        if mesure is None:
            resultat[dimension] = None
        else:
            limite, restant, echeance, _ = mesure
            resultat[dimension] = {'limite': limite, 'restant': restant,
                                   'reset_s': max(0.0, echeance - maintenant) if echeance is not None else None}
    meme_jour = etat.get('jour') == jour
    return dict(resultat, appels_jour=etat['appels_jour'] if meme_jour else 0,
                jetons_jour=etat['jetons_jour'] if meme_jour else 0,
                dernier_appel=etat.get('dernier_appel'), dispo=modele_disponible(etat, maintenant))


def quotas_publics():
    with _verrou:
        epoch = time.time()
        maintenant = time.monotonic()
        jour = datetime.fromtimestamp(epoch).date()
        return {'ok': True, 'genere': epoch, 'rotation': list(ROTATION),
                'modeles': [quota_modele(cle, maintenant, jour) for cle in ROTATION]}


def amorcer_quotas():
    """Un appel minimal par modèle Groq : les trois quotas sont connus dès l'ouverture,
    au lieu d'afficher « — » pour les modèles pas encore sollicités."""
    for cle in ROTATION:
        info = MODELES.get(cle)
        if not info or info['fournisseur'] != 'groq':
            continue
        try:
            groq([{'role': 'user', 'content': 'ok'}], max_tokens=1, temperature=0,
                 modele=info['id'], amorcage=True)
        except Exception:
            pass


def groq(messages, max_tokens=400, temperature=0.7, modele=None, amorcage=False):
    mid = modele or MODELE
    charge = {'model': mid, 'messages': messages, 'temperature': temperature, 'max_tokens': max_tokens}
    if mid.startswith('openai/gpt-oss') and not amorcage:
        # Ces modèles brûlent la sortie en jetons de raisonnement : on la bride et on élargit la marge.
        # (L'amorçage des quotas reste volontairement minimal : quelques dizaines de jetons.)
        charge['reasoning_effort'] = 'low'
        charge['max_tokens'] = max(max_tokens, 900)
    corps = json.dumps(charge).encode('utf-8')
    req = urllib.request.Request(GROQ, data=corps, headers={
        'Authorization': 'Bearer ' + CLE, 'Content-Type': 'application/json',
        'User-Agent': 'relais-pensee/1.0'})
    cle = _GROQ_CLES.get(mid)
    entetes, recu, total_jetons = None, None, 0
    try:
        with urllib.request.urlopen(req, timeout=30) as rep:
            entetes, recu = rep.headers, time.monotonic()
            donnees = json.load(rep)
            usage = donnees.get('usage')
            if isinstance(usage, dict):
                total = usage.get('total_tokens')
                if type(total) is int and total >= 0:
                    total_jetons = total
            return donnees['choices'][0]['message']['content']
    except urllib.error.HTTPError as erreur:
        entetes, recu = erreur.headers, time.monotonic()
        raise
    finally:
        if cle is not None:
            memoriser_quota_groq(cle, entetes, recu, total_jetons)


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
    Le découpage par marqueur et ponctuation ne dépend pas de la langue.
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


GABARIT_SUSPECT = (
    r'undefined|\bnull\b|\{\{|\[\]|\bTODO\b'
    r'|\btype\s+(?:note|constat|hypoth|d[ée]cision|recherche|conclusion)'
    r'|\b\d+\s*(?:mots?|words?)\b'
    r'|\b(?:json|prompt|consigne)\b')
SUSPECT = re.compile(r'phrase\s*\d|starts|\byes\b|' + GABARIT_SUSPECT, re.I)
SUSPECT_EN = re.compile(r'(?:phrase|line)\s*\d|\btype\s+(?:observation|hypothesis|finding|decision|inquiry)\b|'
                        + GABARIT_SUSPECT, re.I)
ANGLAIS = re.compile(r'\b(this|the|and|that|with|from|your|words?|affirms|answer|because)\b', re.I)
FRANCAIS = re.compile(r'\b(le|la|les|des|une|est|pas|que|qui|pour|dans|sur|avec)\b', re.I)
LIGNE_EN = re.compile(r'[·~✓→…] +[^·~✓→…]+[.!?]')


def format_anglais(texte):
    """Vérifie les vrais marqueurs et la fin avant le nettoyage permissif de phrases()."""
    lignes = texte.strip().splitlines()
    return (5 <= len(lignes) <= 6
            and all(LIGNE_EN.fullmatch(ligne.strip()) for ligne in lignes)
            and lignes[-1].strip().startswith('→') and '?' not in lignes[-1])


def qualite(listes, langue='fr'):
    """Refuse les fragments, gabarits et réponses dans l'autre langue."""
    if langue == 'en':
        if not 5 <= len(listes) <= 6 or listes[-1].get('type') != 'decision':
            return False
        if '?' in (listes[-1].get('texte') or ''):
            return False
        suspect, langue_interdite = SUSPECT_EN, FRANCAIS
    else:
        if len(listes) < 3:
            return False
        suspect, langue_interdite = SUSPECT, ANGLAIS
    for p in listes:
        t = (p.get('texte') or '').strip()
        if suspect.search(t) or len(t) < 12:
            return False
        if ' ' not in t:
            return False
        if langue_interdite.search(t):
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


def flux_public(ip, langue='fr'):
    """Flux servi à la place de `pensees.json` : aucune session de travail.

    Si ce visiteur vient de poser une question (moins de 10 min), sa dernière réponse
    est servie ici : la page la garde à l'écran, puisque l'affichage suit le flux.
    """
    now = time.time()
    anglais = langue == 'en'
    boite = {
        'id': 'profond', 'label': 'Thought' if anglais else 'Pensée', 'type': 'profond', 'etat': 'veille',
        'titre': 'THOUGHT' if anglais else 'PENSÉE', 'question': '', 'phrases': [],
        'session_titre': '', 'session_source': 'groq', 'session_debut': int(now),
        'tache': '', 'activite': 'awaiting a question' if anglais else 'attend une question', 'age_pensee': 0,
    }
    memo = _reponses.get((ip, langue)) if ip else None
    if memo and now - memo['t'] < DUREE_MEMOIRE:
        boite.update({
            'question': memo['question'], 'phrases': memo['phrases'],
            'session_debut': int(memo['t']), 'tache': memo['question'],
            'activite': 'answered' if anglais else 'a répondu',
            'age_pensee': round(now - memo['t'], 1), 'etat': 'pense',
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
        "Faut-il mettre un démenti en une si l'erreur n'occupait que trois lignes ?",
        "Peut-on retirer la photo d'un sinistré à sa demande, même si les dons en dépendent ?",
        "Faut-il traduire une alerte en plusieurs langues, quitte à retarder le prochain bulletin ?",
        "En plein débat, faut-il céder son temps de parole au témoin que tous citent sans l'écouter ?",
        "Doit-on publier un sondage défavorable à la cause que défend son propre journal ?",
        "Face à une crue, faut-il ouvrir gratuitement le journal au risque de perdre des abonnés ?",
        "Faut-il retourner dans un village inondé un an plus tôt plutôt que couvrir le sommet du jour ?",
        "Peut-on taire le nom d'une source si cet anonymat rend son témoignage moins crédible ?",
        "Faut-il contredire en direct un invité en deuil ou attendre la fin de l'entretien ?",
        "Doit-on partager un prix de reportage avec l'interprète sans qui personne n'aurait parlé ?",
        "Vaut-il mieux annoncer un risque encore mal connu ou attendre au risque d'alerter trop tard ?",
        "Faut-il imprimer le droit de réponse en entier, quitte à raccourcir son propre éditorial ?",
    ], [
        "L'information libre vaut-elle une sécurité en moins ?",
        "La peur est-elle un bon conseiller politique ?",
        "Faut-il laisser les gens croire ce qui les apaise ?",
        "Une démocratie peut-elle survivre sans frontières ?",
        "Les émeutes font-elles avancer les droits ?",
        "Faut-il préférer l'ordre au droit ?",
        "Peut-on choisir pour la une la grimace d'un élu si elle résume mal son discours ?",
        "Un journal peut-il abandonner son édition papier si ses derniers lecteurs y tiennent ?",
        "Faut-il inviter deux adversaires qui se détestent si leur dispute fait vivre l'émission ?",
        "Peut-on garder une bonne nouvelle pour le dimanche afin de vendre davantage d'exemplaires ?",
        "Une rédaction peut-elle renoncer à une question gênante pour obtenir un second entretien ?",
        "Peut-on couper du montage les hésitations qui rendaient un témoin moins convaincant ?",
        "Faut-il laisser un lecteur se faire huer en public plutôt que désavouer son chroniqueur ?",
        "Peut-on réserver les places du débat aux abonnés fidèles plutôt qu'aux riverains concernés ?",
        "Vaut-il mieux suivre un favori peu bavard qu'un candidat inconnu qui a des idées ?",
        "Peut-on demander à une famille de rentrer chez elle pour la filmer découvrant les dégâts ?",
        "Faut-il supprimer le courrier des lecteurs pour vendre la page à un annonceur ?",
        "Peut-on refuser de citer un journal rival au risque de laisser un fait sans source ?",
        "Faut-il publier la photo d'un enfant mort si elle arrête la guerre ?",
        "Peut-on mentir à tout un pays pour éviter une panique ?",
        "Faut-il laisser une rumeur ruiner un innocent pour protéger un secret d'État ?",
        "Peut-on vendre l'exclusivité d'une catastrophe avant de prévenir les secours ?",
    ]),
    "amour": ("Amour", [
        "Aimer, est-ce renoncer à soi ?",
        "Faut-il tout dire à qui on aime ?",
        "Peut-on aimer deux personnes à la fois ?",
        "Le couple doit-il durer pour être réussi ?",
        "Aimer quelqu'un qui change, est-ce l'aimer encore ?",
        "Faut-il rester par devoir quand l'amour part ?",
        "Faut-il avouer qu'on ne veut pas d'enfant avant le mariage, même au risque de tout perdre ?",
        "Doit-on rendre une lettre encore fermée si la lire permettrait de dissiper un doute ?",
        "Peut-on refuser un cadeau trop cher pour ne pas laisser l'autre se priver ?",
        "Faut-il laisser à son ex le café où l'on a ses habitudes pour lui épargner des rencontres ?",
        "Si l'autre demande du silence après une dispute, faut-il attendre pour présenter ses excuses ?",
        "Doit-on défendre son partenaire face à sa famille, quitte à gâcher le seul repas de l'année ?",
        "Faut-il encourager l'autre à partir étudier si l'on doute de pouvoir aimer à distance ?",
        "Peut-on annuler un premier voyage à deux pour tenir une promesse faite à un vieil ami ?",
        "Faut-il dire à l'autre qu'on entend mal sa voix plutôt que le laisser se croire ignoré ?",
        "Vaut-il mieux accompagner l'autre à un examen médical ou respecter son envie d'y aller seul ?",
        "Faut-il demander pardon pour un mot oublié de l'autre, au risque de raviver sa peine ?",
        "Quand l'un gagne moins, faut-il partager le loyer selon les revenus plutôt qu'à parts égales ?",
    ], [
        "La fidélité est-elle une peur déguisée ?",
        "Le désir peut-il justifier la trahison ?",
        "Aimer, est-ce posséder ?",
        "Vaut-il mieux être aimé ou compris ?",
        "La jalousie est-elle une preuve d'amour ?",
        "Peut-on aimer sans être aimé en retour ?",
        "Peut-on laisser l'autre annoncer la rupture pour garder le beau rôle auprès des amis ?",
        "Faut-il rendre un souvenir de voyage à son ex ou le garder pour lui en refuser le plaisir ?",
        "Peut-on feindre d'aimer les mêmes livres si cette entente donne envie de se revoir ?",
        "Est-il juste de laisser l'autre payer chaque sortie au seul motif qu'il ne proteste jamais ?",
        "Peut-on attendre la fin des vacances pour rompre afin de ne pas perdre sa réservation ?",
        "Vaut-il mieux compter les services rendus que risquer d'en faire davantage que l'autre ?",
        "Peut-on citer une ancienne promesse pour obtenir un oui que l'autre hésite à donner ?",
        "Faut-il cacher une réconciliation à ses amis pour ne pas avoir à leur donner tort ?",
        "Peut-on se montrer distant pour savoir si l'autre fera enfin le premier pas ?",
        "Une confidence peut-elle servir à gagner une dispute si elle reste entre les deux partenaires ?",
        "Peut-on accepter un rendez-vous sans envie pour ne pas dîner seul le soir de son anniversaire ?",
        "Faut-il faire choisir l'autre entre deux villes quand on a déjà écarté celle qu'il préfère ?",
        "Faut-il rester par confort quand l'autre en souffre ?",
        "Peut-on aimer deux personnes en le cachant à chacune ?",
        "Vaut-il mieux être aimé pour ce qu'on n'est pas que pas aimé du tout ?",
        "Faut-il quitter quelqu'un le jour où il tombe malade ?",
    ]),
    "travail": ("Travail", [
        "Travailler pour quoi, au fond ?",
        "Faut-il refuser un travail qui paie bien mais abîme ?",
        "Doit-on dénoncer un collègue incompétent ?",
        "Le droit de ne rien faire existe-t-il ?",
        "Faut-il aimer son travail pour bien le faire ?",
        "Peut-on être loyal envers qui ne l'est pas ?",
        "Faut-il reconnaître devant le client une erreur que seule une stagiaire a remarquée ?",
        "Doit-on former son remplaçant avec soin quand on aurait voulu garder son poste ?",
        "Faut-il donner son créneau de congé à un collègue qui n'a pas vu sa fille depuis un an ?",
        "Peut-on refuser une commande urgente pour tenir le délai promis à un tout petit client ?",
        "Faut-il défendre une candidature atypique si l'on doit ensuite répondre d'un éventuel échec ?",
        "Doit-on ralentir une réunion pour laisser finir un collègue qui cherche ses mots ?",
        "Faut-il prévenir une amie que son idée ne tient pas avant qu'elle la présente à la direction ?",
        "Peut-on refuser des heures en plus pour que dire non reste possible dans toute l'équipe ?",
        "Faut-il maintenir une formation au prix d'une journée de fermeture de l'atelier ?",
        "Doit-on renoncer à une prime pour que les collègues de nuit touchent enfin la leur ?",
        "Faut-il donner son salaire exact à une recrue qui négocie le sien, malgré sa gêne ?",
        "Vaut-il mieux accorder un second essai à un apprenti ou tenir la date de livraison ?",
    ], [
        "Le mérite au travail est-il un conte ?",
        "Faut-il écraser pour monter ?",
        "La paresse est-elle une lucidité ?",
        "Ton patron mérite-t-il ta loyauté ?",
        "Travailler plus pour gagner moins : jusqu'où ?",
        "Faut-il mentir sur son parcours pour exister ?",
        "Peut-on accepter seul les félicitations si citer toute l'équipe risque de lasser le client ?",
        "Faut-il garder pour soi un raccourci de métier pour rester indispensable au bureau ?",
        "Peut-on choisir le collègue le plus docile pour une corvée que personne ne veut faire ?",
        "Vaut-il mieux promettre une réponse à un candidat que lui annoncer un refus en face ?",
        "Peut-on retirer un dossier à une recrue dès qu'il attire l'attention de la direction ?",
        "Faut-il renoncer à soutenir une collègue en réunion pour ne pas perdre son siège au comité ?",
        "Peut-on réserver son aide aux services dont dépend sa prochaine promotion ?",
        "Un chef peut-il noter les vendeurs sur leurs ventes seules si leurs secteurs sont inégaux ?",
        "Peut-on imposer le retour au bureau à toute l'équipe pour justifier le prix du loyer ?",
        "Faut-il laisser un rival s'entêter dans une impasse quand on brigue le même poste que lui ?",
        "Peut-on vanter l'ambiance à une recrue sans lui dire que ses futurs collègues s'en vont ?",
        "Faut-il écarter du repas de départ un ancien collègue pour éviter un malaise avec le chef ?",
        "Faut-il laisser un collègue se noyer pour prendre sa place ?",
        "Peut-on signer un contrat qu'on sait impossible à tenir ?",
        "Vaut-il mieux dénoncer un innocent que perdre son poste ?",
        "Faut-il accepter de licencier dix personnes pour sauver son équipe ?",
    ]),
    "argent": ("Argent", [
        "L'argent rend-il libre ou esclave ?",
        "Faut-il donner ce qu'on ne peut pas garder ?",
        "Peut-on être riche et juste ?",
        "Combien vaut une heure de ta vie ?",
        "Faut-il aider ceux qui n'aident pas ?",
        "Le don sans contrepartie existe-t-il ?",
        "Faut-il rembourser une dette que personne ne peut prouver ?",
        "Vaut-il mieux gagner moins et dormir tranquille ?",
        "Peut-on refuser un héritage qui vient d'un malheur ?",
        "Faut-il payer plus cher pour ne pas profiter de quelqu'un ?",
        "Un salaire qui permet de vivre est-il un dû ou une faveur ?",
        "Faut-il prévenir un ami qu'il prête sans espoir de retour ?",
        "Vaut-il mieux donner que prêter, même sans merci ?",
        "Peut-on s'enrichir en faisant payer ceux qui n'ont pas le choix ?",
        "Faut-il rendre l'argent trouvé si personne ne le réclame ?",
        "Doit-on partager un gain qu'on a gagné seul ?",
        "Faut-il travailler gratuitement pour une cause juste ?",
        "L'argent fait-il le bonheur ou seulement le calme ?",
        "Faut-il prêter à son frère si un retard de remboursement suffit à nous mettre à découvert ?",
        "À table, vaut-il mieux offrir le repas à un ami fauché ou choisir un lieu moins cher ?",
        "Dois-je céder une part de mon héritage à celle qui a pris soin de ma tante sans rien recevoir ?",
        "Faut-il dire son salaire à une collègue qui négocie le sien, même si on le juge trop élevé ?",
        "Dois-je partager ma prime avec le collègue qui m'a formé mais qui n'a rien touché ?",
        "Vaut-il mieux effacer la dette d'un ami ou respecter son désir de la rembourser ?",
        "Faut-il payer le prix convenu à un artisan qui a terminé bien plus vite que prévu ?",
        "Dois-je dire à mon fils que son voyage est trop cher plutôt que de chercher un prétexte ?",
        "Vaut-il mieux donner sans signer ou prêter son nom à une collecte pour attirer d'autres dons ?",
        "Un couple aux revenus inégaux devrait-il partager le loyer en proportion de ses moyens ?",
        "Faut-il avertir la vendeuse que son vieux livre est rare avant de lui proposer un prix ?",
        "Peut-on puiser dans son épargne de précaution pour empêcher un voisin de perdre son logement ?",
    ], [
        "La pauvreté est-elle une faute ?",
        "Faut-il voler pour manger sans honte ?",
        "L'argent achète-t-il la justice ?",
        "Vaut-il mieux être envié que plaint ?",
        "Le partage est-il une politesse des riches ?",
        "Peut-on aimer quelqu'un pour son argent ?",
        "Prendrais-tu l'argent d'un mourant s'il ne peut plus le dépenser ?",
        "Faut-il vendre son silence à celui qui a ruiné ta famille ?",
        "Peut-on laisser un ami payer toujours, en sachant qu'il s'endette ?",
        "Vaut-il mieux hériter d'une fortune sale que bâtir sans rien ?",
        "Peut-on profiter de la détresse d'autrui pour acheter moins cher ?",
        "Faut-il laisser une entreprise couler pour racheter ses locaux ?",
        "Vaut-il mieux mentir sur son salaire que perdre un ami ?",
        "Peut-on prêter à quelqu'un qu'on sait incapable de rembourser ?",
        "Faut-il faire payer l'aide qu'on apporte à un proche ?",
        "Vaut-il mieux un employé mal payé et fidèle qu'un juste salaire ?",
        "Peut-on cacher un défaut de fabrication pour ne pas rembourser ?",
        "Faut-il voler pour nourrir sa famille plutôt que demander ?",
        "Puis-je taire à ma grand-mère que j'ai revendu le cadeau qu'elle a mis si longtemps à payer ?",
        "Puis-je feindre une fin de mois difficile pour ne pas participer au cadeau commun ?",
        "Puis-je choisir un témoin de mariage pour la générosité que j'attends de lui ?",
        "Puis-je vendre ma boutique au plus offrant si je sais qu'il compte la fermer ?",
        "Est-il juste de laisser un ami payer chaque sortie sous prétexte qu'il gagne davantage ?",
        "Puis-je retirer mon don à un musée parce que mon nom ne figurera pas à l'entrée ?",
        "Faut-il réserver les meilleures places aux donateurs plutôt qu'aux bénévoles du festival ?",
        "Peut-on demander à un ami de payer sa place en voiture quand le trajet était prévu sans lui ?",
        "Est-il défendable de choisir le placement le plus rentable sans regarder ce qu'il finance ?",
        "Puis-je exiger de voir les dépenses de ma sœur avant de lui offrir mon aide ?",
        "Faut-il vendre un souvenir commun au plus offrant si mes amis ne peuvent pas suivre ?",
        "Peut-on rappeler le prix d'un cadeau à celui qui refuse de nous rendre un service ?",
    ]),
    "mort": ("Mort", [
        "A-t-on le droit de choisir sa mort ?",
        "Faut-il dire à un enfant que tu vas mourir ?",
        "Peut-on aimer un mort plus qu'un vivant ?",
        "Mourir pour quoi, au juste ?",
        "Faut-il tout tenter, même inutilement ?",
        "Le deuil a-t-il une fin ?",
        "Faut-il parler de la mort aux enfants ?",
        "Peut-on choisir de mourir plutôt que de dépendre des autres ?",
        "Faut-il accompagner un mourant jusqu'au bout, même sans espoir ?",
        "A-t-on le droit de refuser un traitement qui prolonge la vie ?",
        "Faut-il pardonner à ceux qui restent ?",
        "Peut-on choisir d'oublier quelqu'un qu'on a perdu ?",
        "Une mort annoncée doit-elle être dite à tout le monde ?",
        "Faut-il risquer sa vie pour sauver un inconnu ?",
        "Peut-on garder les cendres d'un proche chez soi ?",
        "Faut-il cesser d'espérer pour mieux accompagner ?",
        "La peur de mourir est-elle un bon guide ?",
        "Faut-il prévenir un enfant qu'il peut perdre son parent ?",
        "Faut-il parler de sa mort à un proche qui aborde le sujet quand sa famille demande le silence ?",
        "Puis-je avouer ma peur à un ami mourant qui me demande comment je vais ?",
        "Faut-il laisser un enfant assister aux obsèques s'il le souhaite malgré son appréhension ?",
        "Doit-on reporter un hommage pour que la compagne du défunt puisse y assister ?",
        "Vaut-il mieux nommer l'enfant disparu ou attendre que ses parents parlent de lui les premiers ?",
        "Faut-il inclure dans un faire-part un ami qui a tenu lieu de frère au défunt ?",
        "Dois-je réveiller mon père en fin de vie pour lui dire adieu avant mon départ ?",
        "Faut-il conserver la voix d'une défunte si son dernier message n'était destiné qu'à nous ?",
        "Puis-je demander du relais au chevet de ma mère après lui avoir promis de rester ?",
        "Quand mon père oublie que ma mère est morte, dois-je le lui redire chaque fois ?",
        "Dois-je retrouver un témoin de la vie de mon père si son récit risque de changer mon souvenir ?",
        "Faut-il proposer une nouvelle invitation à une amie en deuil qui a refusé les précédentes ?",
    ], [
        "La vie vaut-elle toujours d'être vécue ?",
        "Mentir sur la mort d'un proche est-il un cadeau ?",
        "Vaut-il mieux mourir que dépendre ?",
        "Le suicide est-il un droit ou une défaite ?",
        "Faut-il oublier pour survivre ?",
        "Peut-on tuer par pitié ?",
        "Faut-il mentir à un mourant pour lui épargner la vérité ?",
        "Peut-on laisser quelqu'un mourir seul pour respecter sa volonté ?",
        "Faut-il sauver un enfant plutôt que deux vieillards ?",
        "Faut-il débrancher quelqu'un contre l'avis de sa famille ?",
        "Faut-il cacher à un mourant qu'il va mourir ?",
        "Peut-on décider pour quelqu'un qui ne peut plus parler ?",
        "Vaut-il mieux mentir sur un deuil que rater un examen ?",
        "Peut-on partir sans dire au revoir pour ne pas souffrir ?",
        "Faut-il sauver un jeune plutôt qu'un vieux si un seul peut vivre ?",
        "Peut-on abréger les souffrances sans demander l'avis ?",
        "Faut-il cacher un testament qui avantage quelqu'un ?",
        "Peut-on refuser le deuil pour aller mieux plus vite ?",
        "Puis-je promettre à un mourant une réconciliation que je ne compte pas tenter ?",
        "Est-il défendable d'éviter une veillée pour garder du défunt une dernière image heureuse ?",
        "Peut-on annoncer un décès par un message collectif pour s'épargner les appels ?",
        "Puis-je demander à un veuf de ne plus parler de sa femme pendant nos repas ?",
        "Est-il acceptable de laisser croire à une amitié avec un défunt devenu célèbre ?",
        "Peut-on vider aussitôt la chambre d'un disparu pour ne plus avoir à y entrer ?",
        "Faut-il taire les torts d'un défunt dans son éloge si ceux qui en ont souffert sont présents ?",
        "Puis-je écarter des funérailles de ma mère une amie que je tiens pour une mauvaise influence ?",
        "Est-il légitime de réclamer la montre d'un défunt avant que ses proches aient pu en parler ?",
        "Peut-on reprocher à une sœur de ne pas pleurer si son calme paraît indifférent aux autres ?",
        "Dois-je refuser ma part de l'entretien d'une tombe au motif que je ne m'y rends jamais ?",
        "Puis-je laisser mon frère annoncer seul la mort de notre père pour m'épargner cette épreuve ?",
    ]),
    "famille": ("Famille", [
        "Doit-on tout à ses parents ?",
        "Faut-il rester ensemble pour un enfant ?",
        "Peut-on choisir sa famille ?",
        "Aimer ses enfants également, est-ce possible ?",
        "Faut-il dire la vérité sur ses origines ?",
        "Le pardon familial est-il un dû ?",
        "Peut-on aimer un enfant sans en avoir voulu ?",
        "Vaut-il mieux un conflit franc qu'une paix silencieuse ?",
        "Faut-il soutenir un frère qu'on juge coupable ?",
        "Doit-on garder un secret de famille pour protéger un enfant ?",
        "Faut-il accepter un parent qu'on n'aime pas ?",
        "Peut-on choisir sa famille comme on choisit ses amis ?",
        "Faut-il laisser un enfant partir sans le retenir ?",
        "Vaut-il mieux une famille modeste unie qu'une famille riche déchirée ?",
        "Faut-il demander pardon à ses enfants ?",
        "Peut-on aimer ses enfants exactement autant l'un que l'autre ?",
        "Faut-il s'occuper d'un parent qui ne l'a jamais fait ?",
        "Doit-on dire à son enfant d'où vient l'argent de la maison ?",
        "Dois-je présenter mes excuses à ma sœur sans attendre qu'elle reconnaisse sa part de tort ?",
        "Faut-il laisser sa fille renoncer au piano même si elle s'est engagée pour le concert ?",
        "Puis-je dire à mon père que ses visites me fatiguent plutôt que d'espacer mes invitations ?",
        "Faut-il demander l'avis d'un enfant avant de raconter en famille une anecdote qui le concerne ?",
        "Dois-je proposer à ma mère de vivre chez nous si mon conjoint hésite à partager notre foyer ?",
        "Faut-il laisser deux frères se réconcilier seuls si le plus jeune demande notre aide ?",
        "Dois-je écouter mon fils critiquer son autre parent sans prendre la défense de celui-ci ?",
        "Faut-il soutenir le départ de sa sœur si elle est la seule à rendre visite à notre père ?",
        "Puis-je inviter mon beau-père sur la photo de famille si mon père craint d'y perdre sa place ?",
        "Faut-il respecter le refus d'un enfant de saluer sa grand-mère par un baiser ?",
        "Dois-je corriger un récit de famille flatteur si ma cousine en a été injustement effacée ?",
        "Faut-il tenir un engagement envers son neveu quand son propre enfant réclame la même soirée ?",
    ], [
        "Le sang oblige-t-il encore ?",
        "Peut-on abandonner un parent devenu insupportable ?",
        "Aimer un enfant, est-ce le vouloir semblable à soi ?",
        "Faut-il mentir pour protéger sa famille ?",
        "La famille est-elle un piège ?",
        "Préfères-tu ta famille ou ta vérité ?",
        "Peut-on préférer un enfant à l'autre sans jamais le dire ?",
        "Faut-il trahir un parent pour protéger son propre enfant ?",
        "Vaut-il mieux abandonner un parent malade que sa vie entière ?",
        "Faut-il dire à un enfant que son père est un criminel ?",
        "Peut-on mentir sur ses origines pour être accepté ?",
        "Faut-il laisser un parent se ruiner pour ne pas le trahir ?",
        "Vaut-il mieux une pension qu'un enfant qu'on n'a pas voulu ?",
        "Peut-on préférer un enfant parce qu'il réussit mieux ?",
        "Faut-il séparer deux frères qui se nuisent ?",
        "Peut-on taire une maladie héréditaire dans la famille ?",
        "Faut-il choisir entre un parent malade et son propre enfant ?",
        "Peut-on abandonner un enfant qui ne vous ressemble pas ?",
        "Puis-je ignorer les appels de ma mère sans lui dire que je les trouve trop fréquents ?",
        "Est-il défendable de rappeler à son fils les sacrifices consentis pour infléchir ses choix ?",
        "Puis-je laisser mon frère porter seul le blâme d'une dispute pour rester le favori ?",
        "Puis-je ne pas inviter ma cousine à Noël pour éviter que son divorce occupe la soirée ?",
        "Est-il juste de comparer deux sœurs si la réussite de l'une fait enfin travailler l'autre ?",
        "Faut-il faire croire à son conjoint que tout va bien pour passer des vacances tranquilles ?",
        "Puis-je confier à mon enfant un reproche que je n'ose pas adresser à son père ?",
        "Peut-on se servir d'une confidence de famille pour avoir le dernier mot dans une dispute ?",
        "Est-il acceptable de laisser sa sœur tout organiser parce qu'elle finit toujours par accepter ?",
        "Puis-je exiger de mon frère qu'il cesse de voir mon ex par loyauté envers moi ?",
        "Peut-on retirer son affection à un proche jusqu'à ce qu'il présente des excuses ?",
        "Faut-il réserver la maison de vacances aux enfants qui viennent le plus souvent nous voir ?",
    ]),
    "justice": ("Justice", [
        "Punir pour quoi ?",
        "Une erreur judiciaire se répare-t-elle ?",
        "Faut-il juger les morts ?",
        "La justice peut-elle pardonner ?",
        "Doit-on obéir à une loi injuste ?",
        "Le doute profite-t-il toujours à l'accusé ?",
        "Faut-il toujours dire la vérité devant un tribunal ?",
        "Peut-on juger un homme pour ce qu'il pense ?",
        "Une loi injuste oblige-t-elle à désobéir ?",
        "Faut-il réparer plutôt que punir ?",
        "Peut-on pardonner sans oublier ?",
        "Faut-il défendre quelqu'un qu'on croit coupable ?",
        "La prison doit-elle punir ou réparer ?",
        "Faut-il se faire justice quand personne n'écoute ?",
        "Un juge peut-il suivre sa conscience contre la loi ?",
        "Faut-il juger les intentions ou seulement les actes ?",
        "Peut-on condamner sans être absolument sûr ?",
        "Faut-il donner la parole à celui qu'on accuse gravement ?",
        "Faut-il défendre un collègue accusé à tort même s'il nous a déjà traités injustement ?",
        "Vaut-il mieux faire réparer un dégât par son auteur ou lui appliquer la sanction prévue ?",
        "Doit-on rendre publique une erreur si la personne lésée préfère une réparation discrète ?",
        "Faut-il entendre à nouveau un candidat si une panne a écourté son entretien ?",
        "Dois-je quitter un jury si je me crois impartial mais que chacun me sait ami d'un candidat ?",
        "À mérite égal, faut-il tirer au sort plutôt que laisser le jury choisir son favori ?",
        "Faut-il verser la même indemnité à tous si certains ont subi des pertes plus lourdes ?",
        "Doit-on rouvrir un classement déjà annoncé si un résultat a été attribué à la mauvaise équipe ?",
        "Faut-il laisser revenir un joueur exclu qui a tenu parole et réparé ses torts ?",
        "Est-il juste de prolonger un délai pour un seul élève qui a dû s'occuper de son père ?",
        "Faut-il écouter séparément deux adversaires si l'un n'ose pas parler devant l'autre ?",
        "Dois-je réclamer une part du mérite pour un collègue qui préfère ne pas se mettre en avant ?",
    ], [
        "La justice est-elle la vengeance des riches ?",
        "Faut-il punir plus fort pour dissuader ?",
        "Un innocent condamné vaut-il mille coupables libres ?",
        "La loi est-elle juste parce qu'elle est la loi ?",
        "Peut-on réparer un meurtre ?",
        "Faut-il juger selon l'époque ?",
        "Faut-il libérer un coupable pour ne pas condamner un innocent ?",
        "Peut-on torturer un homme pour sauver cent personnes ?",
        "Vaut-il mieux punir un innocent que laisser un crime impuni ?",
        "Faut-il obéir à une loi injuste qui protège ta famille ?",
        "Peut-on mentir pour faire condamner un coupable ?",
        "Faut-il libérer un prisonnier qui a vraiment changé ?",
        "Peut-on punir tout un groupe pour trouver un coupable ?",
        "Vaut-il mieux une vengeance qu'une injustice ?",
        "Faut-il obéir à un ordre injuste pour garder son poste ?",
        "Peut-on gracier un riche qui a remboursé sa faute ?",
        "Faut-il condamner un acte commis pour sauver sa vie ?",
        "Peut-on négocier la peine selon la fortune de l'accusé ?",
        "Est-il juste de sanctionner toute une équipe si personne ne veut reconnaître sa faute ?",
        "Peut-on épargner un blâme à la vedette d'un club pour ne pas compromettre la finale ?",
        "Faut-il nommer publiquement celui qui a triché pour que les autres retiennent la leçon ?",
        "Puis-je refuser d'entendre des excuses parce qu'elles risqueraient d'adoucir mon jugement ?",
        "Peut-on écarter un témoignage gênant au seul motif que son auteur s'est déjà trompé ?",
        "Est-il défendable de durcir une sanction parce que le public juge la première trop clémente ?",
        "Dois-je laisser appliquer une règle que je sais absurde parce qu'elle avantage mon équipe ?",
        "Peut-on réserver le droit de contester une note aux élèves dont le dossier est exemplaire ?",
        "Peut-on prendre un silence pour un aveu si un camarade refuse de se justifier en public ?",
        "Puis-je réclamer une punition plus dure pour une faute dont j'ai moi-même été la cible ?",
        "Un arbitre peut-il compenser une erreur passée en fermant les yeux sur la faute suivante ?",
        "Peut-on privilégier une cause facile à gagner pour afficher un meilleur bilan de son action ?",
    ]),
    "liberte": ("Liberté", [
        "Être libre, est-ce faire ce qu'on veut ?",
        "Faut-il limiter la liberté pour protéger ?",
        "Peut-on être libre sans argent ?",
        "La liberté de nuire existe-t-elle ?",
        "Obéir, est-ce renoncer ?",
        "Faut-il choisir sa vie ou l'accepter ?",
        "Prêterais-tu ta voiture à un proche qui s'en sert pour partir vivre loin de toi ?",
        "Faut-il laisser un enfant quitter la chorale à la veille du concert ?",
        "Un journal doit-il défendre le droit de manifester contre sa propre rédaction ?",
        "Rendrais-tu sa promesse à un ami si elle l'empêchait de reprendre ses études ?",
        "Faut-il laisser une chaise vide au repas de famille sans exiger d'explication ?",
        "Une troupe doit-elle accepter qu'une comédienne refuse les saluts du public ?",
        "Paierais-tu un billet de retour à ton fils sans lui demander de rentrer ?",
        "Faut-il proposer un isoloir pour un vote que tous jugent sans enjeu ?",
        "Laisserais-tu ta mère choisir un logement où tu ne pourras guère lui rendre visite ?",
        "Doit-on réserver une salle au silence quand la plupart des élèves veulent discuter ?",
        "Dirais-tu à ton associé qu'il peut refuser ton projet sans perdre ton amitié ?",
        "Faut-il respecter le souhait d'un proche de ne pas connaître ses origines ?",
    ], [
        "La liberté n'est-elle qu'une illusion confortable ?",
        "Faut-il préférer la sécurité au choix ?",
        "La contrainte rend-elle meilleur ?",
        "Vaut-il mieux être libre et seul ?",
        "Peut-on être libre en prison ?",
        "La liberté des autres limite-t-elle la tienne ?",
        "Peut-on garder son samedi libre en laissant toujours le même ami organiser les sorties ?",
        "Refuserais-tu de donner une date de départ pour pouvoir changer d'avis sans prévenir ?",
        "Est-il juste de vanter le libre choix quand une seule option reste abordable ?",
        "Peut-on se dire neutre quand on tait à un ami la voie qu'on le verrait mal choisir ?",
        "Cesserais-tu d'inviter un ami parce qu'il refuse de boire avec les autres ?",
        "Peut-on réclamer le droit de critiquer un spectacle et refuser d'entendre la réplique ?",
        "Au nom de ta liberté, laisserais-tu les autres défaire seuls les cartons du déménagement ?",
        "Peut-on demander à un proche de prouver son indépendance en rompant avec ses amis ?",
        "Ta tranquillité justifie-t-elle de reprocher à un voisin le piano qu'il joue en journée ?",
        "Faut-il traiter d'ingrat celui qui décline un cadeau assorti d'une condition ?",
        "Peut-on quitter une conversation dès que vient le tour de celui qui nous a écoutés ?",
        "Refuserais-tu de choisir le restaurant pour pouvoir ensuite te plaindre du choix ?",
        "Faut-il interdire une idée pour protéger ceux qui la subissent ?",
        "Peut-on empêcher quelqu'un de se détruire s'il le choisit ?",
        "Vaut-il mieux être seul et libre qu'aimé et surveillé ?",
        "Faut-il mentir pour défendre une liberté qu'on n'utilise plus ?",
    ]),
    "pouvoir": ("Pouvoir", [
        "Le pouvoir rend-il mauvais ?",
        "Faut-il suivre celui qui a raison contre la majorité ?",
        "Peut-on gouverner sans mentir ?",
        "Le peuple a-t-il toujours raison ?",
        "Faut-il renoncer au pouvoir pour rester juste ?",
        "Qui protège de ceux qui protègent ?",
        "Une présidente doit-elle céder son dernier temps de parole au seul opposant inscrit ?",
        "Remettrais-tu ton mandat en jeu après avoir abandonné ta principale promesse ?",
        "Faut-il confier la conduite d'une réunion à la stagiaire qui connaît le mieux le dossier ?",
        "Un jury doit-il reconnaître une erreur de jugement au risque de fragiliser son palmarès ?",
        "Renoncerais-tu à ta voix prépondérante pour obliger ton camp à négocier ?",
        "Un entraîneur doit-il assumer devant la presse la consigne qui a coûté le match ?",
        "Faut-il laisser les bénévoles fixer le rythme d'un chantier, quitte à l'allonger ?",
        "Une maire doit-elle recevoir les perdants d'un vote avant de célébrer sa victoire ?",
        "Donnerais-tu à ton successeur les moyens d'abandonner l'œuvre de ton mandat ?",
        "Faut-il expliquer à un candidat pourquoi il a perdu, même s'il peut contester le choix ?",
        "Une directrice doit-elle appliquer à son propre bureau la règle du partage des locaux ?",
        "Défendrais-tu devant ton comité la personne qui a publiquement corrigé tes chiffres ?",
    ], [
        "La démocratie est-elle un luxe ?",
        "Faut-il un maître pour être libre ?",
        "Le pouvoir se mérite-t-il ou se prend-il ?",
        "La loi du plus fort est-elle la vraie loi ?",
        "Faut-il mentir au peuple pour son bien ?",
        "Peut-on être bon et puissant ?",
        "Peut-on faire voter une équipe sur les détails pour lui faire accepter le projet entier ?",
        "Choisirais-tu un adjoint docile plutôt qu'une collègue capable de te succéder ?",
        "Faut-il laisser une querelle diviser deux rivaux si elle consolide ta place ?",
        "Peut-on prolonger une réunion jusqu'au départ de ceux qui défendent un autre avis ?",
        "Un capitaine peut-il réserver ses encouragements aux joueurs qui le soutiennent ?",
        "T'attribuerais-tu le mérite d'un compromis pour rassurer ceux qui te croient faible ?",
        "Peut-on lancer une réforme juste avant son départ pour laisser à un autre les reproches ?",
        "Est-il défendable de créer un titre sans autorité pour calmer une voix critique ?",
        "Faut-il garder le dernier mot sur chaque détail pour que chacun sache qui décide ?",
        "Peut-on présenter son départ comme un risque pour obtenir un nouveau mandat ?",
        "Une responsable peut-elle se taire quand son équipe prend une suggestion pour un ordre ?",
        "Rappellerais-tu à un ami le service que tu lui as rendu pour peser sur son vote ?",
        "Faut-il mentir au peuple pour le bien du peuple ?",
        "Peut-on écarter un rival s'il menace tout ce qu'on a bâti ?",
        "Vaut-il mieux être craint que juste ?",
        "Faut-il laisser mourir un innocent pour éviter une guerre ?",
    ]),
    "technique": ("Technique", [
        "Peut-on aimer une machine ?",
        "Faut-il laisser une intelligence artificielle décider à ta place ?",
        "Le progrès technique libère-t-il ?",
        "Faut-il débrancher ce qui nous soulage ?",
        "Une machine peut-elle être responsable ?",
        "Doit-on transmettre ce qu'on ne comprend pas ?",
        "Une gare doit-elle garder un guichet même si chaque billet y coûte plus cher à vendre ?",
        "Retarderais-tu le lancement d'un jeu pour que ses indices soient aussi audibles ?",
        "Faut-il signaler les mots incertains d'une traduction au risque de ralentir les échanges ?",
        "Un musée doit-il prêter des audioguides plutôt que d'exiger un téléphone personnel ?",
        "Choisirais-tu une prothèse facile à réparer plutôt qu'un modèle plus précis mais scellé ?",
        "Faut-il permettre aux élèves de contester une note automatique devant un professeur ?",
        "Une carte doit-elle montrer les détours accessibles aussi clairement que le trajet rapide ?",
        "Désactiverais-tu les souvenirs automatiques par défaut, quitte à manquer de bons moments ?",
        "Un jeu doit-il proposer un point de sauvegarde avant la fin d'une longue épreuve ?",
        "Garderais-tu une archive sonore imparfaite plutôt que d'y substituer une voix recréée ?",
        "Un agenda partagé doit-il cacher le motif des absences, même si cela complique le relais ?",
        "Faut-il maintenir un ancien format pour que chacun puisse encore lire ses propres textes ?",
    ], [
        "L'intelligence artificielle doit-elle obéir ou contredire ?",
        "Faut-il préférer l'efficace au juste ?",
        "Les écrans nous rendent-ils plus seuls ?",
        "Faut-il interdire ce qui nous remplace ?",
        "La technique a-t-elle réponse à tout ?",
        "Peut-on progresser sans détruire ?",
        "Laisserais-tu un robot présenter tes excuses pour t'épargner une conversation pénible ?",
        "Peut-on classer les idées selon le nombre de clics pour éviter d'avoir à les lire ?",
        "Un jeu peut-il faire perdre une série de victoires à qui prend un jour de repos ?",
        "Ferais-tu taire les alertes peu fréquentes pour améliorer le bilan apparent d'un outil ?",
        "Peut-on remplacer les bancs d'essai par des avis enthousiastes plus faciles à afficher ?",
        "Laisserais-tu un filtre écarter les nouvelles qui risquent de gâcher ton humeur ?",
        "Une messagerie peut-elle afficher le silence d'un ami comme un retard à rattraper ?",
        "Un atelier peut-il jeter un appareil réparable pour écourter la file d'attente ?",
        "Peut-on ne recommander que des auteurs connus pour que le lecteur ne soit jamais déçu ?",
        "Choisirais-tu un logiciel opaque pour pouvoir lui imputer une décision impopulaire ?",
        "Peut-on imposer la caméra en réunion pour distinguer les distraits des attentifs ?",
        "Un site peut-il rendre le défilement sans fin pour retenir un lecteur qui voulait partir ?",
        "Faut-il laisser une machine décider qui vit et qui meurt ?",
        "Peut-on effacer un souvenir à quelqu'un pour son bien ?",
        "Vaut-il mieux un monde parfait sans liberté qu'un monde libre qui souffre ?",
        "Faut-il cacher qu'une machine a décidé pour qu'on l'accepte ?",
    ]),
    "ecologie": ("Écologie", [
        "Faut-il renoncer à voler pour la planète ?",
        "Peut-on imposer la sobriété ?",
        "Une vie humaine vaut-elle une espèce ?",
        "Faut-il arrêter d'avoir des enfants ?",
        "Réparer la nature, est-ce possible ?",
        "Faut-il payer pour ce qu'on détruit ?",
        "Faut-il rendre une rive aux roseaux si le village y perd son unique plage ?",
        "Accepterais-tu une éolienne dans ton paysage plutôt que dans celui du village voisin ?",
        "Une cantine doit-elle servir des fruits tachés au risque de voir des assiettes revenir ?",
        "Faut-il éteindre les projecteurs du clocher pour laisser revenir les chauves-souris ?",
        "Partagerais-tu ton jardin avec des voisins pour éviter de défricher une autre parcelle ?",
        "Doit-on différer la fauche des talus même si le village paraît moins soigné ?",
        "Une commune doit-elle garder un bus peu rempli si c'est le seul qui remplace la voiture ?",
        "Renoncerais-tu à une ascension si le seul sentier longe un nid occupé ?",
        "Faut-il payer la consigne d'un récipient même quand le jetable est offert ?",
        "Un bailleur doit-il isoler d'abord le logement le plus froid plutôt que le plus rentable ?",
        "Soutiendrais-tu la remise en eau d'un marais si ton club y perd son terrain ?",
        "Une ville doit-elle planter des arbres fruitiers quitte à devoir nettoyer les trottoirs ?",
    ], [
        "L'écologie est-elle un luxe de riches ?",
        "Faut-il sacrifier des emplois pour le climat ?",
        "La nature a-t-elle des droits ?",
        "Vaut-il mieux produire ou durer ?",
        "Le confort mérite-t-il la planète ?",
        "Faut-il culpabiliser pour exister ?",
        "Peut-on se féliciter de trier ses déchets pour ne plus se demander quoi acheter ?",
        "Faut-il réserver l'ombre d'une place aux terrasses qui financent ses plantations ?",
        "Continuerais-tu à prendre l'avion si un don suffisait à faire taire tes scrupules ?",
        "Peut-on choisir de beaux emballages jetables pour donner du prestige à un produit sobre ?",
        "Une station doit-elle prolonger sa saison de ski si la neige doit être fabriquée ?",
        "Peut-on reprocher à un voisin sa vieille chaudière sans vouloir l'aider à la remplacer ?",
        "Un festival peut-il se dire sobre en excluant de son bilan les trajets du public ?",
        "Faut-il financer la sauvegarde du seul animal dont la photo attire des donateurs ?",
        "Peut-on vanter le calme d'un centre-ville si le trafic a juste changé de quartier ?",
        "Refuserais-tu un composteur commun pour ne pas avoir à en assurer la permanence ?",
        "Est-il juste de vendre un séjour au calme dans une crique déjà fragilisée par les visites ?",
        "Un club peut-il arroser sa pelouse par temps sec pour ne pas décevoir ses abonnés ?",
        "Peut-on empêcher les gens d'avoir des enfants pour limiter la population ?",
        "Vaut-il mieux raser une forêt pour nourrir une ville ?",
        "Faut-il mentir sur le climat pour que les gens agissent ?",
        "Peut-on laisser un pays polluer s'il nous vend de quoi vivre ?",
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


def enregistrer_question(question, theme=None, humeur='neutre', langue='fr'):
    """Une panne du stockage ne doit jamais empêcher la réponse HTTP."""
    try:
        question = question.strip()[:300]
        if not question:
            return
        ligne = {'t': datetime.now().astimezone().isoformat(timespec='seconds'),
                 'q': question, 'humeur': humeur, 'langue': langue}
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
        if chemin == '/api/public/pensee/quotas':
            return self.envoyer(200, quotas_publics())
        if chemin == '/api/public/pensee/modeles':
            return self.envoyer(200, {'ok': True, 'defaut': DEFAUT, 'modeles': [
                {'id': k, 'label': v['label'], 'court': v['court']} for k, v in MODELES.items()]})
        if chemin == '/api/public/pensee/suggestions':
            return self.suggestions()
        if chemin == '/api/public/pensee/themes':
            return self.liste_themes()
        if chemin in ('/pensees.json', '/pensee.json', '/profond.json'):
            return self.envoyer(200, flux_public(self.ip(), self.langue()))
        if chemin.startswith('/api/'):
            return self.envoyer(404, {'ok': False, 'erreur': 'route inconnue'})
        return self.fichier(chemin)

    def langue(self, requete=None):
        if requete is None:
            requete = parse_qs(urlsplit(self.path).query)
        return langue_effective(requete.get('langue', ['fr'])[0])

    def suggestions(self):
        """Deux questions du même thème : formulation exigeante (vert) et non consensuelle (rouge)."""
        requete = parse_qs(urlsplit(self.path).query)
        themes = THEMES_EN if self.langue(requete) == 'en' else THEMES
        demande = (requete.get('theme') or [''])[0].strip().lower()
        cle = demande if demande in themes else random.choice(list(themes))
        label, bien, mal = themes[cle]
        return self.envoyer(200, {'ok': True, 'theme': cle, 'libelle': label,
                                  'questions': [random.choice(bien), random.choice(mal)]})

    def liste_themes(self):
        themes = THEMES_EN if self.langue() == 'en' else THEMES
        return self.envoyer(200, {'ok': True,
                                  'themes': [{'id': cle, 'libelle': valeur[0]} for cle, valeur in themes.items()]})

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
            texte = transcrire(audio, mime, self.langue())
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
        langue = langue_effective(corps.get('langue'))
        systeme, humeurs = (SYSTEME_EN, HUMEURS_EN) if langue == 'en' else (SYSTEME, HUMEURS)
        humeur = str(corps.get('humeur') or 'neutre').strip().lower()
        if humeur not in humeurs:
            humeur = 'neutre'
        ton = humeurs[humeur]
        contenu = systeme + (' ' if langue == 'en' and ton else '') + ton
        ok, message = quota(self.ip())
        if not ok:
            return self.envoyer(429, {'ok': False, 'erreur': message})
        enregistrer_question(question, corps.get('theme'), humeur, langue)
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
                texte = demander([{'role': 'system', 'content': contenu},
                                  {'role': 'user', 'content': question}], essai,
                                 temperature=1.05 if humeur == 'mauvais' else 0.7)
                if langue == 'en' and not format_anglais(texte):
                    raise ValueError('format de réponse illisible')
                essai_listes = phrases(texte, question)
                if langue == 'en' and len(essai_listes) != len(texte.strip().splitlines()):
                    raise ValueError('découpage de réponse illisible')
                # Un modèle qui répond du charabia est traité comme une panne : on essaie le suivant.
                if not qualite(essai_listes, langue):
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
        _reponses[self.ip(), langue] = {'t': time.time(), 'question': question, 'phrases': listes}
        with _verrou:
            quota_reponse = quota_modele(cle_modele, time.monotonic(), datetime.now().date())
        return self.envoyer(200, {'ok': True, 'modele': cle_modele, 'question': question,
                                  'duree': duree, 'phrases': listes, 'quota': quota_reponse})


if __name__ == '__main__':
    if '--test-filtre' in sys.argv[1:]:
        test_filtre()
        sys.exit(0)
    rotation_historique()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8901
    if not CLE:
        sys.exit('clé Groq absente')
    # Les quotas des trois modèles sont mesurés en tâche de fond : l'écoute HTTP démarre sans attendre.
    threading.Thread(target=amorcer_quotas, daemon=True).start()
    print(f'relais sur http://127.0.0.1:{port}  (modèle {MODELE}, quota {PAR_MINUTE}/min {PAR_HEURE}/h)')
    ThreadingHTTPServer(('127.0.0.1', port), Relais).serve_forever()
