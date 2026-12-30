"""Pure rules for selecting a change's version. All evidence is verified by the caller."""


def identity(source):
    return {k: source[k] for k in ("commit", "profile", "release")}


def choose(default, retained, migrations, binding, linked):
    """Return identity, explanation and whether a separate source must be retained."""
    primary = retained or default
    selected = (binding or {}).get("selection")
    if binding is not None and "selection" in binding:
        if (not isinstance(selected, dict)
                or set(selected) != {"source", "commit", "profile", "release"}
                or selected["source"] not in ("default", "migration", "retained")):
            raise ValueError("invalid selection")
    if migrations:
        if (migrations[-1]["to"] != primary["commit"]
                or any(a["to"] != b["previous"]["commit"]
                       for a, b in zip(migrations, migrations[1:]))):
            raise ValueError("verify migration history")
        earlier = [identity(m["previous"]) for m in migrations]
        if selected and identity(selected) not in earlier + [identity(primary)]:
            raise ValueError("verify original selection before migration")
        if binding and not selected and (not linked or identity(linked) not in earlier + [identity(primary)]):
            raise ValueError("migration does not explain workspace version")
        return identity(primary), "migration", False
    if selected:
        if identity(selected) != identity(primary) or selected["source"] == "migration":
            raise ValueError("selection differs from verified primary version")
    elif binding:
        if not linked:
            raise ValueError("unknown original workspace installation")
        if retained:
            if identity(linked) != identity(retained):
                raise ValueError("retained version conflicts with workspace")
        else:
            return identity(linked), "workspace", True
    return identity(primary), "retained" if retained else "default", False
