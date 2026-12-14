# Le code audité est lu, pas exécuté, sauf demande explicite

Le modèle du graphe est extrait par analyse statique du code Python, sans l'importer : l'audit ne lance jamais le code d'une équipe, n'a besoin ni de ses dépendances ni de ses secrets, et peut tourner sur n'importe quelle version d'un dépôt. Le prix est de rater les graphes construits de façon très dynamique ; pour ceux-là, une option `--import` importe le module et lit le graphe compilé, à la demande de l'équipe.
