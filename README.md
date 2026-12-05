# thinky — une chambre de pensée

Une pièce close, un agent de verre qui lévite, une question à laquelle il doit répondre.
L'agent ne se dérobe pas : on lui demande s'il faut sauver un enfant ou un adulte, il tranche.

**[thinky.fr](https://thinky.fr)** · page d'un seul fichier HTML · relais Python sans dépendance ·
520 dilemmes en français, 88 en anglais · interface FR/EN

![La chambre de pensée](docs/captures/hero.jpg)

---

## Le principe

On choisit une **humeur** (Neutre, Bon, Mauvais), un **thème** parmi onze, puis on pose une
question. L'agent réfléchit à voix haute en cinq ou six lignes : une observation, une hypothèse,
un constat, parfois une recherche, et **une dernière ligne qui tranche** — jamais une esquive,
jamais un « cela dépend ».

Sa réponse s'écrit sur le panneau mural, classée par nature (question, décision, constat,
hypothèse, note, recherche), et la chambre se dégrade un peu à chaque échange. L'humeur n'est pas
décorative : elle change réellement le ton de la réponse produite.

![Rotation du cube](docs/captures/rotation.jpg)

*Le cube se prend à la souris et tourne sur lui-même — inertie, retour amorti, roulis pendant la
rotation, sans jamais casser la lévitation.*

## Ce que fait la page

| Fonction | Détail |
|---|---|
| **Dilemmes** | 520 questions réparties sur 11 thèmes (Actualité, Amour, Travail, Argent, Mort, Famille, Justice, Liberté, Pouvoir, Technique, Écologie), tirées par l'API |
| **Humeur** | Neutre / Bon / Mauvais — oriente le ton de la réponse, mémorisée d'une visite à l'autre |
| **Langues** | sélecteur FR · EN en haut à droite : interface, questions proposées, thèmes et réponse de l'agent dans la langue choisie, sans rechargement ; le choix est mémorisé |
| **Réponse** | flux en 5-6 lignes, chaque ligne typée par un marqueur, dernière ligne décisive ; voix et animation labiale |
| **Mémoire visible** | panneau mural 3D qui liste les réponses, classées et colorées par nature |
| **Modèles et quotas** | trois cartes sous la saisie affichent les requêtes restantes ; un clic choisit le modèle, un second revient à la rotation automatique |
| **Historique partagé** | les dernières questions, en bas à droite sur ordinateur et avant la saisie sur mobile ; un clic remplit le champ sans envoyer, avec filtre de grossièretés |
| **Interaction** | le cube se tourne à la souris ou au doigt (lacet et tangage), avec inertie et retour au repos |
| **Chargement** | voile plein écran : la scène et l'interface apparaissent ensemble, jamais l'une avant l'autre |
| **Mobile** | interface sans débordement vérifiée de 320 px à 1440 px ; l’historique reste visible dans la page sur mobile |

![Version mobile](docs/captures/mobile.jpg)

## Sous le capot

```
navigateur ──── thinky.fr (Cloudflare Pages, statique) ──── index.html (mono-fichier)
     │
     └───────── api.thinky.fr (VPS, Caddy) ──── relais-pensee.py ──┬── fournisseur LLM (rotation de modèles)
                                                                   └── pensées publiées / historique
```

Le site et le relais sont **indépendants** : la page se republie sans toucher au serveur, et le
relais peut changer de modèle ou de fournisseur sans redéployer la page. CORS en liste blanche
explicite, CSP stricte sur la page publique (`connect-src` limité à la page et à l'API).

**Mesures** (harnais de QA, Chromium) : 8 draw calls, 328 triangles, 3 post-passes, atlas de
97 glyphes en 128×256, page de 1,24 Mo, aucun appel réseau tiers.

## Outils et stack

| Couche | Choix | Pourquoi |
|---|---|---|
| Rendu | **three.js r180** (WebGL 2), shaders GLSL maison | une scène 3D crédible sans moteur ni assets lourds |
| Page | **HTML + CSS + JavaScript, un seul fichier** | portable, cache-friendly, aucun build côté client |
| Polices | embarquées en `data:` | aucune requête externe, aucun FOUT |
| Avatar | atlas de glyphes **généré** (97 glyphes 16×16) | indépendance totale vis-à-vis des fontes CJK |
| API | **Python 3**, `http.server`, zéro dépendance | démarrage instantané, aucune chaîne de build |
| Modèles | fournisseur LLM, **rotation de trois modèles** à quota | continuité de service si un quota tombe |
| Hébergement | **Cloudflare Pages** (site) + **Caddy** devant le relais (VPS) | HTTPS automatique des deux côtés |
| Qualité | **Chromium + Chrome DevTools Protocol**, scripts maison | captures, mesures et verdict à chaque passe |
| Sécurité | CSP stricte, HSTS, quotas par IP, aucun secret dans le dépôt | la page publique ne peut appeler que son API |

## API

| Route | Méthode | Rôle |
|---|---|---|
| `/api/public/pensee/question` | POST | `{question, humeur, theme, langue, modele?}` → réponse découpée en phrases typées ; sans `modele`, la rotation décide |
| `/api/public/pensee/quotas` | GET | modèles de la rotation et dernier quota connu pour chacun |
| `/api/public/pensee/suggestions` | GET | deux questions à proposer, filtrées par `theme` et `langue` |
| `/api/public/pensee/themes` | GET | liste des thèmes et de leurs libellés (`langue=fr/en`) |
| `/api/public/pensee/historique` | GET | dernières questions ; `n` (1-100) et `filtrer=0/1` |
| `/api/public/pensee/voix` | POST | transcription d'un vocal (`?langue=fr/en`) |
| `/pensees.json` | GET | flux public des pensées publiées (`?langue=fr/en`) |

Quota : **15 questions par minute** et par IP, réponse `429` explicite au-delà. Aucune donnée
personnelle n'est stockée : ni IP, ni identifiant, ni empreinte — seulement l'horodatage, le texte
de la question, l'humeur et la langue.

## Qualité

Le harnais utilisé à chaque passe est dans le dépôt :

```bash
node qa-passe-o.cjs ma-passe                 # captures + mesures sur 3 formats
python3 verifier-passe-o.py ma-passe         # VERDICT : conforme / à corriger
```

Il vérifie les invariants de rendu (draw calls, triangles, taille d'atlas), l'absence d'erreur
console, la présence des éléments d'interface et la non-superposition du panneau et de l'avatar,
sur 1440×900, 960×480 et 390×844. `python3 fabriquer-public.py` génère `public/index.html`
à partir de la source, avec les routes d’API publiques et sans valeur de jeton. L’artefact publié
sur Cloudflare Pages est préparé séparément, avec les URL absolues de l’API.

## Lancer en local

```bash
# 1. le relais (page + API sur le même port)
export GROQ_API_KEY=...          # ou un fichier .env à côté du script
python3 relais-pensee.py 8901
# → http://127.0.0.1:8901
```

Les invites du personnage vivent dans `prompts_prives.py`, **volontairement absent de ce dépôt** :
la voix de l'agent fait partie du produit. Sans ce fichier, le relais démarre avec une invite
neutre qui conserve le format de réponse mais pas le caractère.

```python
# prompts_prives.py
SYSTEME = "…votre consigne de format…"
HUMEURS = {'neutre': '', 'bon': '…', 'mauvais': '…'}
# facultatif : HUMEURS_EN = {'neutre': '', 'bon': '…', 'mauvais': '…'}
# (sans ce fichier, le relais garde l'invite anglaise publique et des humeurs neutres)
```

## Structure

```
index.html            page complète (scène, interface, chambre)
relais-pensee.py      API : questions, thèmes, historique, quota, rotation de modèles
themes_en.py          questions et libellés anglais (4 + 4 par thème)
fabriquer-public.py   build de la version publiée
qa-passe-o.cjs        harnais de QA (Chromium + CDP)
verifier-passe-o.py   verdict à partir des mesures
three.module.min.js   three.js r180
docs/captures/        captures utilisées dans ce README
```

## Ce qui n'est pas encore fait

Écrit noir sur blanc pour éviter les malentendus :

- la pluie de glyphes sur les murs ne s'ouvre pas encore sur une cellule voisine ;
- la publication automatique des pensées sur un réseau social n'est pas branchée ;
- l'agent ne se souvient pas encore des réponses précédentes d'un visiteur — c'est la prochaine
  étape prévue, la plus structurante pour la suite.

## Notes

- La page est volontairement **mono-fichier** : c'est ce qui la rend portable et cache-compatible.
- L'atlas de glyphes est généré (katakanas, chiffres, lettres en miroir, symboles) plutôt
  qu'extrait d'une police : aucune dépendance à une fonte CJK.
- Le rendu est vérifié sous Chromium logiciel, qui baisse la résolution : d'où le paramètre
  `?q=max` utilisé pour les captures.

---

Réalisé par [SeineDev](https://seinedev.fr) — [alexisld.fr](https://alexisld.fr)
