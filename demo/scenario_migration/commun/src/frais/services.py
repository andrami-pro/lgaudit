"""Services externes simulés : virement bancaire et messagerie."""


class Virement:
    def payer(self, montant: float, beneficiaire: str, idempotency_key: str) -> str:
        return f"virement-{idempotency_key[:8]}"


class Messagerie:
    def envoyer(self, destinataire: str, texte: str, idempotency_key: str) -> None:
        return None


virement = Virement()
messagerie = Messagerie()


def fils_termines_depuis(duree) -> list[str]:
    """Identifiants des fils terminés depuis plus de `duree` (simulé : aucun)."""
    return []
