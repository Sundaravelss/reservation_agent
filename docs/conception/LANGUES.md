# Répondre dans la langue du client

Le commercial prépare l’entretien en français. L’assistant de démonstration peut clarifier une demande, présenter une disponibilité indicative et relancer un dossier en français ou en anglais. La langue du client et celle de l’interface de travail sont deux paramètres indépendants. Les noms propres des hôtels et des salons restent ceux du catalogue.

## Choix de la langue au moment de répondre

| Ordre | Signal fourni au graphe | Exemple |
| --- | --- | --- |
| 1 | Consigne explicite du client pour la réponse en cours | « Please reply in English » sélectionne `en`, même après un premier échange en français. |
| 2 | Préférence du bénéficiaire, vérifiée, active et consentie pour cette portée | Une préférence `fr-CA` mobilise le modèle français. Une demande ponctuelle ne crée aucune préférence durable. |
| 3 | Langue établie dans l’échange client | Un échange en anglais sélectionne `en`. Un message transféré et sa signature doivent être écartés avant de déterminer ce contexte. |
| 4 | Langue par défaut configurée pour la boîte | Le français est le choix de la démo si tous les signaux précédents sont absents. |

Pour le signal prioritaire, une détection indéterminée (`und`), plusieurs langues sans choix clair (`mul`) ou une langue non prise en charge orientent vers le commercial. Le graphe renvoie un motif exploitable. Un changement de langue conserve les contrôles de destinataire, de révision et de fraîcheur du planning.

Le module attend des signaux **structurés**. La détection à partir d’un courriel libre, la validation de la préférence dans le registre client et une interface de correction restent à raccorder. Les identifiants de politique et de salles sont indépendants de la langue. Pour tester la sélection dans le graphe existant, passer au paramètre `authorization` le champ `language={"explicit": "en-GB", "preference": "fr"}` en plus des habilitations habituelles.

## Dates, heures et autres conventions locales

« 03/04/2027 » admet deux lectures. Le chemin LangGraph intercepte ce format et renvoie une demande de mois écrit en toutes lettres avant la consultation de l’inventaire. Il fait de même pour une année à deux chiffres. Le canal peut aussi fournir le drapeau structuré `date_ambiguous=True` pour une ambiguïté détectée en amont. L’inventaire attend ensuite une date normalisée, par exemple `2027-04-03`. La transformation du texte libre « 3 avril 2027 » appartient à l’adaptateur d’entrée.

Pour l’extension produit, conserver le fuseau du lieu de l’événement avec les horaires et l’indiquer à l’écran, surtout pour un organisateur dans un autre pays. En cas d’heure inexistante ou répétée lors du changement de saison, demander confirmation avant consultation. Stocker les dates de calendrier indépendamment des horodatages. Pour un futur devis, conserver le montant décimal et le code devise explicite. Formater l’affichage selon la locale confirmée. L’anglais seul ne détermine ni le fuseau ni la devise.

## Rejouer avant l’entretien

Depuis `project/accor`, lancer les tests avec l’environnement qui contient LangGraph.

```sh
PYTHONPATH=src ../../learning/lca-evals/travel-assistant/.venv/bin/python -m unittest discover -s tests/unit -v
PYTHONPATH=src ../../learning/lca-evals/travel-assistant/.venv/bin/python evals/run_inventory.py
```

Le test `test_date_uncertainty_before_lookup` vérifie que l’inventaire n’est jamais appelé pour la date ambiguë. Les autres cas vérifient la priorité des signaux, les langues non prises en charge, les trois modèles de réponse anglais et le retour au commercial pour une demande de réservation ou de remise. Les douze cas d’inventaire conservent leurs décisions françaises de référence.

**Question d’entretien.** « Un client écrit en français, demande la réponse en anglais et indique 03/04/2027. Que faites-vous ? »  
**Réponse.** « Je réponds en anglais selon sa demande explicite et je lui fais préciser le mois avant de consulter les salles. Quand il confirme le 3 avril, le dossier porte une date unique. Je peux alors consulter le planning de l’hôtel et lui donner une disponibilité indicative. »
