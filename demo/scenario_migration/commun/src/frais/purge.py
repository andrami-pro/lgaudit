"""Tâche planifiée : supprime les fils terminés depuis plus de 30 jours (rétention RGPD)."""

from datetime import timedelta

RETENTION = timedelta(days=30)


def purger_fils_termines(checkpointer, fils_termines: list[str]) -> int:
    for thread_id in fils_termines:
        checkpointer.delete_thread(thread_id)
    return len(fils_termines)
