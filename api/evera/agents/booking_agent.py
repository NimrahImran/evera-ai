"""Home Services agent and Health Appointments agent.

Both follow the same steps, only the catalogue differs:
  service? -> area? -> search providers -> check slots -> propose -> wait for "Yes".
"""
from __future__ import annotations

from ..core.catalog import HEALTH_CATEGORIES, HOME_CATEGORIES, providers, services, slot_dates
from ..core.nlu import DAY_PARTS
from ..config import now_pkt
from ..tools import bookings as booking_tools
from ..tools import providers as provider_tools
from . import actions
from .base import Context, Reply
from .messages import t

AREA_LIST = ["DHA", "Clifton", "Gulshan-e-Iqbal", "PECHS", "North Nazimabad", "Saddar"]


class BookingAgent:
    name = "booking"
    categories: set[str] = set()
    ask_service_key = "ask_service_home"

    def handle(self, ctx: Context) -> Reply:
        p = ctx.parsed
        draft = dict(ctx.state.get("draft") or {})
        if draft.get("agent") != self.name:
            draft = {"agent": self.name}
        if p.service_id and services()[p.service_id].category in self.categories:
            if p.service_id != draft.get("service_id"):
                draft = {"agent": self.name, "service_id": p.service_id}
        for key in ("date", "time", "day_part"):
            if getattr(p, key):
                draft[key] = getattr(p, key)
        if p.time and not p.day_part:
            draft.pop("day_part", None)  # an exact time replaces "morning/evening"
        if p.area:
            ctx.remember(area=p.area)
        if p.female_request:
            draft["female_request"] = True
        ctx.remember(draft=draft)

        if not draft.get("service_id"):
            return Reply(t(self.ask_service_key, ctx.lang), self.name,
                         suggestions=self.service_suggestions())
        area = ctx.area
        if not area:
            return Reply(t("ask_area", ctx.lang), self.name,
                         cards=[{"type": "area_picker"}], suggestions=AREA_LIST)

        note = self._validate_date(ctx, draft)
        if ctx.selection:
            return self._propose_selection(ctx, draft, area)
        return self._search(ctx, draft, area, note)

    # ---------------------------------------------------------------- steps --
    def _validate_date(self, ctx: Context, draft: dict) -> str:
        first, last = slot_dates()
        today = now_pkt().date().isoformat()
        d = draft.get("date")
        if d and (d < max(first, today) or d > last):
            ctx.tracer.add("guard", "date.validate", f"{d} outside slot calendar {first}..{last}", status="fixed")
            draft.pop("date", None)
            ctx.remember(draft=draft)
            return t("bad_date", ctx.lang, first=max(first, today), last=last)
        return ""

    def _search(self, ctx: Context, draft: dict, area: str, note: str) -> Reply:
        sid = draft["service_id"]
        svc = services()[sid]
        with ctx.tracer.step("tool", "search_providers", {"service": svc.name, "area": area}) as s:
            found = provider_tools.search_providers(sid, area)
            s["result"] = [f"{x['name']} ({x['rating']})" for x in found]
        if not found:
            areas = sorted({a for pr in providers().values() if pr.service_id == sid for a in pr.areas})
            return Reply(t("no_providers", ctx.lang, service=svc.name, area=area, areas=", ".join(areas[:6])),
                         self.name, suggestions=areas[:4])

        exact = draft.get("date") and draft.get("time")
        options = []
        with ctx.tracer.step("tool", "check_availability",
                             {"date": draft.get("date"), "time": draft.get("time"),
                              "day_part": draft.get("day_part")}) as s:
            for pr in found:
                slots = provider_tools.check_availability(
                    pr["provider_id"], draft.get("date"), None if exact else draft.get("time"),
                    None if draft.get("time") else draft.get("day_part"), limit=12 if exact else 3)
                options.append({**pr, "slots": slots})
            s["result"] = {o["name"]: len(o["slots"]) for o in options}

        # choice ("pehla wala") picks a listed provider
        if ctx.parsed.choice and draft.get("options"):
            idx = ctx.parsed.choice - 1
            listed = draft["options"]
            if idx < len(listed):
                chosen = next((o for o in options if o["provider_id"] == listed[idx]), None)
                if chosen and chosen["slots"]:
                    pick = self._match_slot(chosen["slots"], draft)
                    if pick:
                        return self._propose(ctx, draft, area, chosen, pick, note)

        if exact:
            for o in options:
                hit = next((sl for sl in o["slots"] if sl["slot"] == draft["time"]), None)
                if hit:
                    return self._propose(ctx, draft, area, o, hit, note)
            when = booking_tools.slot_label(draft["date"], draft["time"])
            ctx.tracer.add("guard", "conflict.slot_unavailable", when, status="fixed")
            for o in options:
                o["slots"] = o["slots"][:3]
            note = (note + " " if note else "") + t("exact_unavailable", ctx.lang, when=when)

        if not any(o["slots"] for o in options) and (draft.get("date") or draft.get("time") or
                                                       draft.get("day_part")):
            # Nothing at the requested time: relax the filters step by step, and say so honestly.
            for relaxed in ({"date": draft.get("date")}, {}):
                if relaxed == {"date": draft.get("date")} and not draft.get("date"):
                    continue
                for o in options:
                    o["slots"] = provider_tools.check_availability(o["provider_id"], relaxed.get("date"), limit=3)
                if any(o["slots"] for o in options):
                    ctx.tracer.add("agent", "availability.relaxed", relaxed or "any date/time", status="fixed")
                    note = (note + " " if note else "") + t("no_slots", ctx.lang, service=svc.name, area=area) \
                        + " " + t("nearest_slots", ctx.lang)
                    for key in ("time", "day_part") if relaxed else ("date", "time", "day_part"):
                        draft.pop(key, None)
                    break

        options = [o for o in options if o["slots"]]
        if not options:
            return Reply(t("no_slots", ctx.lang, service=svc.name, area=area), self.name,
                         suggestions=["Tomorrow", "Any time"] if ctx.lang == "en" else ["Kal", "Koi bhi waqt"])
        draft["options"] = [o["provider_id"] for o in options]
        ctx.remember(draft=draft)
        when = self._when_text(ctx, draft)
        text = t("options", ctx.lang, service=svc.name, area=area, when=when)
        if note:
            text = f"{note} {text}"
        if draft.get("female_request"):
            text += " " + t("female_note", ctx.lang)
        for o in options:
            for sl in o["slots"]:
                sl["label"] = booking_tools.slot_label(sl["date"], sl["slot"])
        return Reply(text, self.name, cards=[{"type": "providers", "service_id": svc.service_id,
                                              "service": svc.name, "area": area, "items": options}])

    def _match_slot(self, slots: list[dict], draft: dict) -> dict | None:
        if draft.get("time"):
            return next((s for s in slots if s["slot"] == draft["time"]), None)
        wanted = DAY_PARTS.get(draft.get("day_part") or "")
        if wanted:
            return next((s for s in slots if s["slot"] in wanted), None)
        return slots[0]

    def _propose_selection(self, ctx: Context, draft: dict, area: str) -> Reply:
        sel = ctx.selection or {}
        pr = providers().get(str(sel.get("provider_id")))
        if not pr or pr.service_id != draft["service_id"] or area not in pr.areas:
            ctx.tracer.add("guard", "selection.validate", "provider does not match request", status="blocked")
            return self._search(ctx, draft, area, "")
        d, slot = str(sel.get("date")), str(sel.get("slot"))
        if not provider_tools.is_slot_free(pr.provider_id, d, slot):
            return alternatives(ctx, {"service_id": draft["service_id"], "date": d, "area": area},
                                t("slot_taken", ctx.lang), self.name)
        info = {"provider_id": pr.provider_id, "name": pr.name, "rating": pr.rating, "verified": pr.verified}
        return self._propose(ctx, draft, area, info, {"date": d, "slot": slot}, "")

    def _propose(self, ctx: Context, draft: dict, area: str, prov: dict, slot: dict, note: str) -> Reply:
        svc = services()[draft["service_id"]]
        payload = {"service_id": svc.service_id, "provider_id": prov["provider_id"], "provider": prov["name"],
                   "date": slot["date"], "slot": slot["slot"], "area": area, "amount": svc.min_price}
        action_id = actions.create(ctx, "book", payload)
        when = booking_tools.slot_label(slot["date"], slot["slot"])
        text = t("confirm_booking", ctx.lang, service=svc.name, provider=prov["name"], when=when, area=area,
                 amount=svc.min_price, max=svc.max_price)
        if note:
            text = f"{note} {text}"
        card = {"type": "confirmation", "action_id": action_id, "kind": "book",
                "summary": {"service": svc.name, "provider": prov["name"], "rating": prov.get("rating"),
                            "verified": prov.get("verified"), "when": when, "area": area,
                            "amount": svc.min_price, "price_max": svc.max_price}}
        return Reply(text, self.name, cards=[card],
                     suggestions=["Yes, confirm", "No"] if ctx.lang == "en" else ["Haan, confirm", "Nahi"])

    def _when_text(self, ctx: Context, draft: dict) -> str:
        parts = []
        if draft.get("date"):
            parts.append(booking_tools.slot_label(draft["date"], "09:00").split(",")[0])
        if draft.get("day_part"):
            parts.append(draft["day_part"])
        if not parts:
            return ""
        return (" for " if ctx.lang == "en" else " (") + " ".join(parts) + ("" if ctx.lang == "en" else ")")

    def service_suggestions(self) -> list[str]:
        return [s.name for s in services().values() if s.category in self.categories][:6]


class HomeServicesAgent(BookingAgent):
    name = "home_services"
    categories = HOME_CATEGORIES
    ask_service_key = "ask_service_home"


class HealthAgent(BookingAgent):
    name = "health"
    categories = HEALTH_CATEGORIES
    ask_service_key = "ask_service_health"


HOME = HomeServicesAgent()
HEALTH = HealthAgent()


def alternatives(ctx: Context, p: dict, lead: str, agent_name: str) -> Reply:
    """After a conflict, show other free slots for the same service/area/day."""
    agent = HEALTH if agent_name == "health" else HOME
    draft = {"agent": agent.name, "service_id": p["service_id"]}
    if p.get("date"):
        draft["date"] = p["date"]
    ctx.remember(draft=draft)
    reply = agent._search(ctx, draft, p.get("area") or ctx.area, "")
    reply.text = f"{lead} {reply.text}"
    return reply
