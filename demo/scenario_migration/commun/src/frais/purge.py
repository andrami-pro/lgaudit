"""Tâche planifiée : supprime les fils terminés depuis plus de 30 jours (rétention RGPD).

Lancée chaque nuit par .github/workflows/purge.yml : `python -m frais.purge`.
"""

import os
from datetime import timedelta

RETENTION = timedelta(days=30)


def purger_fils_termines(checkpointer, fils_termines: list[str]) -> int:
    for thread_id in fils_termines:
        checkpointer.delete_thread(thread_id)
    return len(fils_termines)


if __name__ == "__main__":
    from langgraph.checkpoint.postgres import PostgresSaver

    from frais.services import fils_termines_depuis

    with PostgresSaver.from_conn_string(os.environ["POSTGRES_URL"]) as checkpointer:
        purger_fils_termines(checkpointer, fils_termines_depuis(RETENTION))
