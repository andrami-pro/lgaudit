Voici l'explication du constat, d'après la règle et le code réel de `interrupt_handler`.

**Ce que lgaudit a vu** — Dans `src/email_assistant/email_assistant_hitl.py`, le nœud `interrupt_handler` (fonction commençant ligne 179) contient quatre appels `tool.invoke` à l'intérieur de sa boucle `for tool_call in state["messages"][-1].tool_calls` : ligne 199 (outils non-HITL exécutés directement), ligne 255 (branche `accept`), lignes 284 et 294 (branche `edit` pour `write_email` et `schedule_meeting`). Le nœud boucle ensuite vers `llm_call` via `Command(goto=...)`.

**Ce qui peut arriver** — Quand `interrupt()` est levé, LangGraph reprend le nœud depuis sa première ligne, et les `interrupt()` déjà résolus retournent immédiatement leur réponse sauvegardée. Dans ce code, deux scénarios concrets :

1. Le LLM renvoie `[search_memory, write_email]`. `search_memory` s'exécute (ligne 199), puis `interrupt()` bloque sur `write_email`. Quand l'utilisateur valide dans Agent Inbox, le nœud repart du début : `search_memory` est **réexécuté une deuxième fois**.
2. Le cas grave : le LLM renvoie deux outils HITL, `[write_email, schedule_meeting]`. Premier passage : `interrupt(write_email)`. À la reprise après accept, `write_email` est exécuté — **l'email est envoyé** — puis `interrupt(schedule_meeting)` bloque à nouveau. À la deuxième reprise, le nœud repart encore du début, `interrupt(write_email)` retourne « accept » instantanément, et `tool.invoke` ligne 255 s'exécute **encore** : l'email part deux fois.

**Correction minimale** — Séparer l'approbation de l'exécution (pattern HITL standard) : `interrupt_handler` ne fait que les `interrupt()` et stocke les tool_calls approuvés (avec args éventuellement édités) dans l'état ; un nouveau nœud `execute_tools`, placé après, exécute les `tool.invoke` :

```python
# Dans State : ajouter un champ
approved_tool_calls: list

# interrupt_handler : remplacer chaque tool.invoke par :
approved.append({"name": tool_call["name"], "args": tool_call["args"], "id": tool_call["id"]})
# (avec edited_args dans la branche "edit") et retourner :
return Command(goto="execute_tools" if approved else goto,
               update={"messages": result, "approved_tool_calls": approved})

# Nouveau nœud, exécuté une seule fois par tool_call :
def execute_tools(state) -> Command[Literal["llm_call"]]:
    result = []
    for tc in state["approved_tool_calls"]:
        tool = tools_by_name[tc["name"]]
        observation = tool.invoke(tc["args"])
        result.append({"role": "tool", "content": observation, "tool_call_id": tc["id"]})
    return Command(goto="llm_call",
                   update={"messages": result, "approved_tool_calls": []})

# Graphe :
agent_builder.add_node("execute_tools", execute_tools)
```

Alternative plus courte mais moins propre : garder les appels en place et les rendre idempotents via une clé `executed_tool_call_ids` dans l'état, vérifiée avant chaque `tool.invoke`.

**Si l'équipe assume le risque** — bloc de dérogation à coller dans `pyproject.toml` :

```toml
[[tool.lgaudit.derogations]]
regle = "LGA201"
endroit = "interrupt_handler"
justification = "À compléter : pourquoi ce n'est pas un risque ici (ex : les outils sont eux-mêmes idempotents)."
auteur = ""
date = ""
```

Je fais la correction ?
