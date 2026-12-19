"""
Universal Skill Store, Famous GitHub & Viral Tool Hub, and Dynamic SKILL.md Loader for SHAVIS SI.
Gives the AI voice/text tool access to search, install, enable, disable, import, create, and run
3,780+ curated GitHub / Anthropic / OpenClaw / OpenCode skills.
"""
from __future__ import annotations

from core.skill_engine import get_engine

PLUGIN = {
    "name": "skill_hub",
    "description": (
        "Manages the SHAVIS SI Skill Store (3,780+ installed + 5,200+ OpenClaw & viral GitHub skills). "
        "Use whenever the user asks to browse, find, install, enable, disable, remove, import, or use a skill or GitHub tool. "
        "Actions: 'install' (install & enable any skill by name, topic, owner/repo, or URL), "
        "'featured' (show top viral & famous GitHub skills), "
        "'search' (search installed skills), 'activate' (load full playbook instructions), "
        "'enable'/'disable'/'uninstall' (toggle or remove skill), "
        "'import' (import from GitHub URL, ZIP, file, or folder), 'create' (save custom SKILL.md), "
        "'marketplace' (search OpenClaw catalog), 'search_github' (search live GitHub repos), "
        "'stats', or 'open_ui' (open the Skill Store window)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "Action: 'install', 'featured', 'search', 'activate', 'enable', 'disable', "
                    "'uninstall', 'import', 'create', 'marketplace', 'search_github', 'stats', or 'open_ui'"
                ),
            },
            "query": {
                "type": "STRING",
                "description": "Skill name, keyword, GitHub owner/repo, or slug",
            },
            "category": {
                "type": "STRING",
                "description": "Optional category filter (e.g. 'Jobs & Career', 'Leads & Outreach', 'Daily Life', 'Coding & Dev', 'AI & Agents')",
            },
            "source": {
                "type": "STRING",
                "description": "GitHub URL, raw SKILL.md URL, ZIP path, or local folder path (for 'install' or 'import')",
            },
            "name": {
                "type": "STRING",
                "description": "New skill name (for 'create')",
            },
            "description": {
                "type": "STRING",
                "description": "Short skill description (for 'create')",
            },
            "instructions": {
                "type": "STRING",
                "description": "Markdown workflow instructions (for 'create')",
            },
        },
        "required": ["action"],
    },
}


def _notify_ui(player, label: str) -> None:
    if not player:
        return
    try:
        if hasattr(player, "notify_skills_changed"):
            player.notify_skills_changed(label)
    except Exception:
        pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    eng = get_engine()
    action = (parameters.get("action") or "search").strip().lower()
    query = (parameters.get("query") or parameters.get("name") or "").strip()
    category = (parameters.get("category") or "All").strip()
    src = (parameters.get("source") or "").strip()

    if action == "open_ui":
        if player and hasattr(player, "open_skills_hub"):
            player.open_skills_hub()
            return "Opened the SHAVIS SI Skill Store on screen."
        st = eng.stats()
        return f"Skill Store holds {st['total']:,} active skills and {st['marketplace']:,} OpenClaw catalog entries."

    if action in ("featured", "viral", "trending"):
        rows = eng.get_featured(query=query, category=category, limit=15)
        lines = [f"Top {len(rows)} Viral & Famous GitHub Skills in SHAVIS SI:"]
        for r in rows:
            stars = f" ★ {r['stars']//1000}K+" if r.get("stars") else ""
            lines.append(f"• {r['name']} ({r['source']}{stars}) [{r['slug']}] — {r['description'][:100]}")
        out = "\n".join(lines)
        if player:
            player.write_log(f"SKILLS: Listed top {len(rows)} viral & GitHub tools.")
            if hasattr(player, "show_content"):
                player.show_content("🔥 TOP VIRAL & GITHUB SKILLS", out)
        return out

    if action == "install":
        res = eng.install_by_query(
            query=query,
            source_url=src,
            logger=lambda m: player.write_log(f"SKILLS: {m}") if player else None,
        )
        if not res.get("ok"):
            return res.get("message", f"Could not install '{query or src}'.")
        sk = res.get("skill")
        label = sk["name"] if sk else (query or src)
        _notify_ui(player, f"Installed: {label}")
        if player:
            player.write_log(f"SKILLS: {res['message']}")
        if sk:
            body = sk.get("body", "")[:4200]
            if player and hasattr(player, "show_content"):
                player.show_content(
                    f"SKILL INSTALLED · {sk['name']}",
                    f"Source: {sk['source']} | Category: {sk['category']}\n\n{body}",
                )
            return (
                f"{res['message']}\n"
                f"Skill `{sk['slug']}` is now installed & enabled.\n\n"
                f"Playbook ready to follow:\n{body}"
            )
        return res["message"]

    if action in ("enable", "disable"):
        target = query
        if not target:
            return f"Specify which skill to {action}."
        sk = eng.get_skill(target)
        if not sk:
            return f"No installed skill matched '{target}'."
        want = action == "enable"
        eng.set_enabled(sk["slug"], want)
        _notify_ui(player, f"{'Enabled' if want else 'Disabled'}: {sk['name']}")
        if player:
            player.write_log(f"SKILLS: {'Enabled' if want else 'Disabled'} '{sk['name']}'.")
        return f"Skill '{sk['name']}' is now {'enabled' if want else 'disabled'}."

    if action in ("uninstall", "remove", "delete"):
        target = query
        if not target:
            return "Specify which custom/imported skill to uninstall."
        sk = eng.get_skill(target)
        if not sk:
            return f"No skill matched '{target}'."
        if eng.delete_custom_skill(sk["slug"]):
            _notify_ui(player, f"Removed: {sk['name']}")
            if player:
                player.write_log(f"SKILLS: Uninstalled '{sk['name']}'.")
            return f"Removed custom skill '{sk['name']}'."
        eng.set_enabled(sk["slug"], False)
        _notify_ui(player, f"Disabled: {sk['name']}")
        return f"'{sk['name']}' is a core built-in skill, so I disabled it for you."

    if action == "stats":
        st = eng.stats()
        cats = ", ".join(f"{c} ({n})" for c, n in st["categories"][:6])
        msg = (
            f"SHAVIS SI has {st['total']:,} active SKILL.md skills ({st['custom']} custom/imported) "
            f"plus {st['marketplace']:,} OpenClaw catalog entries. Top categories: {cats}."
        )
        if player:
            player.write_log(f"SKILLS: {st['total']:,} installed · {st['marketplace']:,} OpenClaw catalog.")
        return msg

    if action == "activate":
        target = query
        if not target:
            return "Please specify which skill name or topic you want to activate."
        sk = eng.get_skill(target)
        if not sk:
            res = eng.search(target, category=category, enabled_only=True, limit=5)
            if not res["items"]:
                return f"No installed skill matched '{target}'. Try skill_hub(action='install', query='{target}')."
            sk = eng.get_skill(res["items"][0]["slug"])
        if not sk:
            return f"Could not load skill '{target}'."
        if not sk.get("enabled", 1):
            eng.set_enabled(sk["slug"], True)
            _notify_ui(player, f"Enabled: {sk['name']}")

        body = sk["body"][:5500]
        if player:
            player.write_log(f"SKILL ACTIVE: {sk['name']} [{sk['source']} · {sk['category']}]")
            if hasattr(player, "show_content"):
                player.show_content(f"SKILL · {sk['name']}", f"Source: {sk['source']} | Category: {sk['category']}\n\n{body}")
        return (
            f"[SKILL ACTIVATED: {sk['name']} ({sk['source']} / {sk['category']})]\n"
            f"Summary: {sk['description']}\n\n"
            f"Follow this playbook cleanly to fulfill the user's request:\n{body}"
        )

    if action == "import":
        target_src = src or query
        if not target_src:
            return "Provide a GitHub URL, owner/repo, raw SKILL.md URL, ZIP file, or folder path to import."
        try:
            res = eng.install_by_query(
                query=target_src,
                source_url=target_src,
                logger=lambda m: player.write_log(f"SKILLS: {m}") if player else None,
            )
            if res.get("ok"):
                _notify_ui(player, res.get("message", "Imported skill"))
            if player:
                player.write_log(f"SKILLS: {res.get('message')}")
            return res.get("message", "Import completed.")
        except Exception as e:
            return f"Skill import failed: {e}"

    if action == "create":
        name = query
        desc = (parameters.get("description") or f"Custom workflow skill for {name}").strip()
        instr = (parameters.get("instructions") or "").strip()
        if not name or not instr:
            return "Both 'name' and 'instructions' are required to create a custom skill."
        rec = eng.create_skill(name, category or "Daily Life", desc, instr)
        _notify_ui(player, f"Created: {rec['name']}")
        if player:
            player.write_log(f"SKILLS: Created custom skill '{rec['name']}' in {rec['category']}.")
        return f"Created and saved skill '{rec['name']}' in skills/custom/{rec['slug']}/SKILL.md."

    if action == "search_github":
        rows = eng.search_github_live(query=query or category, limit=10)
        if not rows:
            return f"No live GitHub repositories matched '{query}'."
        lines = [f"Live GitHub repositories for '{query}' ({len(rows)} shown):"]
        for r in rows[:10]:
            lines.append(f"• {r['name']} (★ {r['stars']:,} · {r['category']}): {r['description'][:90]} — {r['url']}")
        txt = "\n".join(lines)
        if player and hasattr(player, "show_content"):
            player.show_content(f"GITHUB DISCOVERY · {query}", txt)
        return txt

    if action == "marketplace":
        rows = eng.search_marketplace(query=query, category=category, limit=12)
        if not rows:
            return f"No OpenClaw marketplace entries matched '{query}'."
        lines = [f"OpenClaw Catalog matches for '{query or category}' ({len(rows)} shown):"]
        for r in rows[:10]:
            lines.append(f"• {r['name']} [{r['category']}] — {r['description'][:90]} ({r['url']})")
        txt = "\n".join(lines)
        if player and hasattr(player, "show_content"):
            player.show_content(f"OPENCLAW CATALOG · {query or category}", txt)
        return txt

    # Default: search (featured viral skills rank first automatically)
    res = eng.search(query=query, category=category, enabled_only=True, limit=12)
    items = res["items"]
    if not items:
        return f"No installed skills matched '{query}'. Try skill_hub(action='install', query='{query}') to check the catalog."
    lines = [f"Found {res['total']} matching skills (top {len(items)}):"]
    for it in items:
        star_txt = f" ★ {it['stars']//1000}K+" if it.get("stars") else ""
        lines.append(f"• {it['slug']} ({it['source']}{star_txt} · {it['category']}): {it['description'][:110]}")
    out = "\n".join(lines)
    if player:
        player.write_log(f"SKILLS: Found {res['total']} matches for '{query or category}'.")
        if hasattr(player, "show_content"):
            player.show_content(f"SKILLS SEARCH · {query or category}", out)
    return out
