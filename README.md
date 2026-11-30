# Chambre de pensée — thinky.fr

Une pièce close. Un agent de verre qui lévite. Une question à laquelle il doit répondre — et
qui décide, un peu, de ce qu'il devient.

**En ligne : [thinky.fr](https://thinky.fr)** · Site mono-fichier (three.js), relais Python
autonome, aucune dépendance front.

![La chambre](docs/captures/scene.jpg)

---

## Le concept

L'agent ne se dérobe pas. On lui demande s'il faut sauver un enfant ou un adulte, il tranche.
On lui demande s'il faut mentir pour protéger quelqu'un, il tranche encore. Chaque réponse est
écrite sur le panneau mural, colorée selon sa nature (question, décision, constat, hypothèse,
note), et la chambre se dégrade à mesure que les réponses s'accumulent.

L'humeur choisie avant d'envoyer — **Neutre / Bon / Mauvais** — n'est pas décorative : elle
oriente réellement la réponse du modèle. Un thème (Actualité, Amour, Travail, Argent, Mort,
Famille, Justice, Liberté, Pouvoir, Technique, Écologie) filtre les questions proposées, et
l'historique public des dernières questions s'affiche en texte flottant à droite, avec un
filtre de grossièretés.

## Ce qu'il y a dedans

| Élément | Détail |
|---|---|
| Scène | three.js r180, 3 post-passes, FXAA — **8 draw calls, 328 triangles** |
| Avatar | cube de verre, pluie de 97 glyphes (atlas 128×256), lévitation, rotation au glissement |
| Mur | panneau mural 3D (CHAMBRE / agent / légende des six marques), colonne de pluie qui révèle la cellule voisine |
| Page | **un seul fichier HTML** de 1,24 Mo, aucune feuille de style externe, polices embarquées |
| API | relais Python sans dépendance (`http.server`), **424 dilemmes** sur 11 thèmes, rotation de modèles, quota 15 req/min |
| Qualité | harnais de QA qui joue 3 formats (1440×900, 960×480, 390×844) et rend un verdict |

![Rotation](docs/captures/rotation.jpg)

## Architecture

```
navigateur ──── thinky.fr (Cloudflare Pages, statique) ──── index.html (mono-fichier)
     │
     └───────── api.thinky.fr (VPS, Caddy) ──── relais-pensee.py ──┬── Groq (rotation de modèles)
                                                                   └── pensées.json / historique.jsonl
```

Le relais est **indépendant du site** : le site peut être republié sans le toucher, et le relais
peut changer de modèle ou de fournisseur sans redéployer la page. Le CORS est une liste blanche
explicite, la page publique tourne sous CSP stricte (`connect-src` limité à `'self'` et à l'API).

## Les invites du personnage

Le relais charge `SYSTEME` et `HUMEURS` depuis `prompts_prives.py`, **volontairement absent de ce
dépôt** : la voix de l'agent (y compris les deux registres « bon » et « mauvais ») fait partie du
produit. Sans ce fichier, le relais démarre avec une invite neutre qui conserve le format de
réponse (5-6 lignes, marqueurs, dernière ligne qui tranche) mais pas le caractère.

Pour faire tourner votre propre version, créez `prompts_prives.py` à côté du relais :

```python
SYSTEME = "…votre consigne de format…"
HUMEURS = {'neutre': '', 'bon': '…', 'mauvais': '…'}
```

## Lancer en local

```bash
# 1. la page (n'importe quel serveur statique fait l'affaire)
python3 -m http.server 8080

# 2. le relais
export GROQ_API_KEY=...          # ou un fichier .env à côté du script
python3 relais-pensee.py 8901
```

La page interroge `/api/public/pensee/...` en relatif ; si le relais tourne ailleurs, changez la
constante `API` en tête de script ou servez la page depuis le même hôte.

## API

| Route | Méthode | Rôle |
|---|---|---|
| `/api/public/pensee/question` | POST | `{question, humeur, theme}` → réponse découpée en phrases typées |
| `/api/public/pensee/suggestions` | GET | deux questions à proposer, filtrées par `theme` |
| `/api/public/pensee/themes` | GET | liste des thèmes et de leurs libellés |
| `/api/public/pensee/historique` | GET | dernières questions ; `n` (1-100) et `filtrer=0/1` |
| `/pensees.json` | GET | flux public des pensées publiées |

Quota : **15 questions par minute** et par IP, réponse `429` explicite au-delà. Aucune donnée
personnelle n'est stockée : ni IP, ni identifiant, ni empreinte — seulement l'horodatage, le texte
de la question et l'humeur.

## Qualité

Le dépôt contient le harnais utilisé à chaque passe :

```bash
node qa-passe-o.cjs ma-passe                 # captures + mesures des 3 formats
python3 verifier-passe-o.py ma-passe         # VERDICT : conforme / à corriger
```

Il vérifie les invariants de rendu (draw calls, triangles, taille d'atlas), l'absence d'erreur
console, la présence des éléments d'interface, et la non-superposition du panneau et de l'avatar
sur les trois formats. `fabriquer-public.py` produit la version publiée (URLs absolues, options de
mise au point retirées) à partir de la source de préproduction.

## Structure

```
index.html            page complète (scène, interface, chambre)
relais-pensee.py      API : questions, thèmes, historique, quota, rotation de modèles
fabriquer-public.py   build de la version publiée
qa-passe-o.cjs        harnais de QA (Chromium + CDP)
verifier-passe-o.py   verdict à partir des mesures
three.module.min.js   three.js r180
docs/captures/        captures utilisées dans ce README
```

## Notes

- La page est volontairement **mono-fichier** : c'est ce qui la rend portable et cache-compatible.
- L'atlas de glyphes est généré (97 glyphes 16×16, katakanas, chiffres, lettres en miroir,
  symboles) et non extrait d'une police : aucune dépendance à une fonte CJK.
- Le rendu est vérifié sous Chromium logiciel : la page baisse sa résolution dans ce cas, d'où le
  paramètre `?q=max` utilisé dans les captures.

---

Réalisé par [SeineDev](https://seinedev.fr) — alexisld.fr
