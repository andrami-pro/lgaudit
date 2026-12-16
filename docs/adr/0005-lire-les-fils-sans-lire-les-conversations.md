# Les fils en cours se lisent dans la base du checkpointer, sans les conversations

`lgpact diff --threads` compte les fils qu'un changement perdrait en ouvrant la base du checkpointer, en lecture seule et seulement quand l'équipe la donne. On n'utilise pas la bibliothèque de LangGraph pour cela : son désérialiseur importe des classes et appelle des constructeurs, et lister les points de reprise par son API charge toutes les conversations. lgpact lit les tables (SQLite, Postgres), décode les types simples et laisse les objets en octets. Il ne garde que ce qui nomme un nœud en attente : canaux, versions, chemins des tâches. Les rapports ne contiennent que des comptes par nœud, jamais un identifiant de fil, un contenu ou l'adresse de la base.

Le prix est de dépendre d'un format interne. Les versions 0.3 à 1.3 de LangGraph sont vérifiées contre `get_state().next`, et la CI rejoue cette vérification sur une base SQLite et une base Postgres. Un format inconnu ou chiffré n'est pas deviné : le fil est compté comme illisible (LGA003).

Les comptes ajoutent un constat (LGA106), ils n'en retirent jamais. Zéro fil en attente ne rouvre pas la porte fermée par LGA101 : la base lue peut être celle d'un autre environnement, et un fil peut se mettre en pause entre la mesure et le déploiement. C'est à l'équipe de l'écrire dans une dérogation.
