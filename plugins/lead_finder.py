"""
Local Business & Shop Owner Lead Finder + WhatsApp Outreach Plugin for SHAVIS.
Fetches business names, phone numbers, websites, and addresses from OpenStreetMap
Overpass API + public web directory search, exports CSV, and sends WhatsApp outreach
with user confirmation.
"""
from __future__ import annotations

import csv
import json
import re
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests
from bs4 import BeautifulSoup

LEADS_JSON = Path(__file__).resolve().parent / "leads_data.json"
LEADS_CSV  = Path(__file__).resolve().parent / "leads_export.csv"

PLUGIN = {
    "name": "lead_finder",
    "description": (
        "Finds local shops, business owners, phone numbers, emails, and websites by business type "
        "and city (e.g. 'hardware shops in Pune', 'restaurants in Austin'), exports CSV leads, "
        "and initiates WhatsApp outreach to extracted phone numbers (with user confirmation). "
        "Actions: 'find_leads', 'list_leads', 'export_csv', or 'whatsapp_outreach'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'find_leads', 'list_leads', 'export_csv', or 'whatsapp_outreach'",
            },
            "query": {
                "type": "STRING",
                "description": "Shop or business category, e.g. 'electronics shop', 'bakery', 'gym', 'salon'",
            },
            "location": {
                "type": "STRING",
                "description": "City or neighborhood, e.g. 'Mumbai', 'Delhi', 'Austin', 'London'",
            },
            "phone": {
                "type": "STRING",
                "description": "Target phone number or saved lead index (for 'whatsapp_outreach')",
            },
            "business_name": {
                "type": "STRING",
                "description": "Optional shop/business name (for 'whatsapp_outreach')",
            },
            "message": {
                "type": "STRING",
                "description": "Outreach message text to send via WhatsApp",
            },
        },
        "required": ["action"],
    },
    "behavior": "NON_BLOCKING",
}

_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{3,5}")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")


def _clean_phone(raw: str) -> str:
    digits = re.sub(r"[^\d+]", "", raw or "")
    if len(re.sub(r"\D", "", digits)) < 8 or len(re.sub(r"\D", "", digits)) > 15:
        return ""
    return digits


def _load_leads() -> list[dict]:
    if not LEADS_JSON.exists():
        return []
    try:
        d = json.loads(LEADS_JSON.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save_leads(leads: list[dict]) -> None:
    LEADS_JSON.write_text(json.dumps(leads, indent=2, ensure_ascii=False), encoding="utf-8")


def _scrape_website_contacts(url: str) -> tuple[list[str], list[str]]:
    phones: list[str] = []
    emails: list[str] = []
    if not url or not url.startswith("http"):
        return phones, emails
    try:
        resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0 SHAVIS/1.0"})
        if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
            soup = BeautifulSoup(resp.text[:140000], "html.parser")
            for a in soup.select("a[href^='tel:']"):
                p = _clean_phone(a.get("href", "").replace("tel:", ""))
                if p and p not in phones:
                    phones.append(p)
            txt = soup.get_text(" ")
            for m in _PHONE_RE.findall(txt[:25000]):
                p = _clean_phone(m)
                if p and p not in phones:
                    phones.append(p)
                if len(phones) >= 2:
                    break
            emails = [e for e in _EMAIL_RE.findall(txt[:25000]) if not e.endswith((".png", ".jpg", ".svg"))][:1]
    except Exception:
        pass
    return phones, emails


def _query_nominatim_direct(query: str, location: str, limit: int = 12) -> list[dict]:
    leads = []
    try:
        geo = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": f"{query} {location}".strip(), "format": "json", "extratags": 1, "addressdetails": 1, "limit": 25},
            timeout=10,
            headers={"User-Agent": "SHAVIS-LeadFinder/1.0"},
        )
        if geo.status_code != 200:
            return []
        for item in geo.json():
            tags = item.get("extratags") or {}
            name = (item.get("name") or item.get("display_name", "").split(",")[0]).strip()
            if not name:
                continue
            phone = _clean_phone(tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or "")
            email = tags.get("email") or tags.get("contact:email") or ""
            website = tags.get("website") or tags.get("contact:website") or tags.get("url") or ""
            if not phone and website:
                ph_list, em_list = _scrape_website_contacts(website)
                if ph_list:
                    phone = ph_list[0]
                if not email and em_list:
                    email = em_list[0]
            if not phone:
                continue
            leads.append({
                "name": name,
                "phone": phone,
                "whatsapp": f"https://wa.me/{re.sub(r'[^0-9]', '', phone)}",
                "email": email,
                "website": website,
                "address": item.get("display_name", location)[:120],
                "category": query,
                "source": "OSM Nominatim",
            })
            if len(leads) >= limit:
                break
    except Exception:
        pass
    return leads


def _query_overpass(query: str, location: str, limit: int = 12) -> list[dict]:
    leads = []
    try:
        geo = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location, "format": "json", "limit": 1},
            timeout=10,
            headers={"User-Agent": "SHAVIS-LeadFinder/1.0"},
        )
        if geo.status_code != 200 or not geo.json():
            return []
        lat = float(geo.json()[0]["lat"])
        lon = float(geo.json()[0]["lon"])
        s, n, w, e = lat - 0.07, lat + 0.07, lon - 0.07, lon + 0.07
        kw = re.sub(r"[^a-zA-Z0-9\s]", "", query).strip().split()[0].lower() if query.strip() else ""
        overpass_q = (
            f'[out:json][timeout:12];('
            f'nwr["name"]["phone"]({s},{w},{n},{e});'
            f'nwr["name"]["contact:phone"]({s},{w},{n},{e});'
            f');out center 80;'
        )
        elements = []
        for endpoint in (
            "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
        ):
            try:
                ov = requests.post(
                    endpoint,
                    data={"data": overpass_q},
                    timeout=14,
                    headers={"User-Agent": "SHAVIS-LeadFinder/1.0"},
                )
                if ov.status_code == 200:
                    elements = ov.json().get("elements", [])
                    break
            except Exception:
                continue
        for el in elements:
            tags = el.get("tags", {})
            name = (tags.get("name") or "").strip()
            if not name:
                continue
            blob = " ".join(f"{k} {v}" for k, v in tags.items()).lower()
            if kw and kw not in ("shop", "store", "business") and kw not in blob:
                continue
            phone = _clean_phone(tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or "")
            if not phone:
                continue
            addr_parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""), tags.get("addr:city", location)]
            addr = ", ".join(p for p in addr_parts if p).strip(", ")
            leads.append({
                "name": name,
                "phone": phone,
                "whatsapp": f"https://wa.me/{re.sub(r'[^0-9]', '', phone)}",
                "email": tags.get("email") or tags.get("contact:email") or "",
                "website": tags.get("website") or tags.get("contact:website") or "",
                "address": addr or location,
                "category": tags.get("shop") or tags.get("amenity") or query,
                "source": "OpenStreetMap",
            })
            if len(leads) >= limit:
                break
    except Exception:
        pass
    return leads


def _query_web_leads(query: str, location: str, limit: int = 10) -> list[dict]:
    leads = []
    try:
        from ddgs import DDGS
        hits = []
        with DDGS() as ddgs:
            for q in (f"{query} in {location} phone contact", f"{query} {location} official website phone"):
                try:
                    for r in ddgs.text(q, max_results=6):
                        hits.append(r)
                except Exception:
                    pass

        seen_urls = set()
        for r in hits:
            title = (r.get("title") or "").split("|")[0].split("-")[0].strip()
            href = (r.get("href") or "").strip()
            if not href or href in seen_urls:
                continue
            seen_urls.add(href)
            snippet = r.get("body") or ""
            phones = [_clean_phone(m) for m in _PHONE_RE.findall(snippet)]
            phones = [p for p in phones if p]
            emails = [e for e in _EMAIL_RE.findall(snippet) if not e.endswith((".png", ".jpg"))]

            if not phones:
                ph2, em2 = _scrape_website_contacts(href)
                phones.extend(ph2)
                if not emails:
                    emails.extend(em2)

            if phones:
                ph = phones[0]
                leads.append({
                    "name": title[:80] or "Local Business",
                    "phone": ph,
                    "whatsapp": f"https://wa.me/{re.sub(r'[^0-9]', '', ph)}",
                    "email": emails[0] if emails else "",
                    "website": href,
                    "address": location,
                    "category": query,
                    "source": "Web Directory",
                })
                if len(leads) >= limit:
                    break
    except Exception:
        pass
    return leads


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "find_leads").strip().lower()
    query = (parameters.get("query") or "").strip()
    location = (parameters.get("location") or "").strip()

    if action == "list_leads":
        leads = _load_leads()
        if not leads:
            return "No saved leads yet. Run find_leads first."
        lines = [f"Saved Business Leads ({len(leads)}):"]
        for i, l in enumerate(leads[:15], 1):
            lines.append(f"{i}. {l['name']} | Tel: {l['phone']} | {l['address']} ({l['source']})")
        txt = "\n".join(lines)
        if player and hasattr(player, "show_content"):
            player.show_content("SAVED BUSINESS LEADS", txt)
        return txt

    if action == "export_csv":
        leads = _load_leads()
        if not leads:
            return "No leads available to export."
        with open(LEADS_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["name", "phone", "whatsapp", "email", "website", "address", "category", "source"])
            writer.writeheader()
            for row in leads:
                writer.writerow({k: row.get(k, "") for k in writer.fieldnames})
        return f"Exported {len(leads)} leads to {LEADS_CSV}."

    if action == "whatsapp_outreach":
        phone_arg = (parameters.get("phone") or "").strip()
        biz_name = (parameters.get("business_name") or "").strip()
        msg = (parameters.get("message") or "").strip()
        if not msg:
            return "Please provide the outreach message text to send."

        leads = _load_leads()
        target_phone = ""
        if phone_arg.isdigit() and 1 <= int(phone_arg) <= len(leads):
            rec = leads[int(phone_arg) - 1]
            target_phone = rec["phone"]
            biz_name = biz_name or rec["name"]
        elif phone_arg:
            target_phone = _clean_phone(phone_arg)
        elif biz_name:
            for rec in leads:
                if biz_name.lower() in rec.get("name", "").lower():
                    target_phone = rec["phone"]
                    biz_name = rec["name"]
                    break

        digits = re.sub(r"[^\d]", "", target_phone)
        if not digits:
            return "Could not find a valid phone number for WhatsApp outreach."

        # Safety confirmation gate before dispatching external outreach
        try:
            from core.confirm import ask_confirmation
            ok = ask_confirmation(
                f"WhatsApp Outreach → {biz_name or digits}",
                f"Number: {target_phone}\nMessage: {msg[:180]}",
                timeout=60.0,
            )
            if not ok:
                return f"Cancelled WhatsApp outreach to {biz_name or digits}."
        except Exception:
            pass

        wa_url = f"https://wa.me/{digits}?text={urllib.parse.quote(msg)}"
        webbrowser.open(wa_url)
        out_msg = f"Opened WhatsApp outreach chat for {biz_name or digits} ({target_phone}) with your message pre-filled."
        if player:
            player.write_log(f"LEADS: {out_msg}")
        return out_msg

    # Default: find_leads
    if not query or not location:
        return "Specify both the business/shop category (query) and city/area (location)."

    leads = _query_nominatim_direct(query, location, limit=8)
    if len(leads) < 6:
        leads.extend(_query_overpass(query, location, limit=8 - len(leads)))
    if len(leads) < 6:
        leads.extend(_query_web_leads(query, location, limit=8 - len(leads)))

    # Deduplicate by normalized phone digits
    seen = set()
    unique = []
    for l in leads:
        d = re.sub(r"\D", "", l["phone"])
        if d and d not in seen:
            seen.add(d)
            unique.append(l)

    if not unique:
        return f"No public phone numbers found for '{query}' in '{location}'. Try a broader category or major city name."

    existing = _load_leads()
    existing_phones = {re.sub(r"\D", "", x.get("phone", "")) for x in existing}
    for l in unique:
        if re.sub(r"\D", "", l["phone"]) not in existing_phones:
            existing.insert(0, l)
    _save_leads(existing[:200])

    # Auto-export CSV
    try:
        with open(LEADS_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["name", "phone", "whatsapp", "email", "website", "address", "category", "source"])
            writer.writeheader()
            for row in unique:
                writer.writerow({k: row.get(k, "") for k in writer.fieldnames})
    except Exception:
        pass

    lines = [f"LEAD FINDER: '{query}' in {location} ({len(unique)} phone numbers extracted)\n"]
    for i, l in enumerate(unique, 1):
        extra = f" | Web: {l['website']}" if l.get("website") else ""
        lines.append(f"{i}. {l['name']}\n   Phone: {l['phone']} | WhatsApp: {l['whatsapp']}\n   Addr: {l['address']}{extra} [{l['source']}]")
    report = "\n".join(lines)
    if player:
        player.write_log(f"LEADS: Extracted {len(unique)} shop/business phone numbers in {location}.")
        if hasattr(player, "show_content"):
            player.show_content(f"LEADS · {query.upper()} ({location})", report)
    return report
