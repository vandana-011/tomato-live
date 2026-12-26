"""AI support. The model never touches the database: it calls five read-only tools whose
data was loaded for ONE order after checking that the customer owns it."""
import json
import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import rules
from app.core.exceptions import AppError
from app.database import utcnow
from app.integrations import ai_provider
from app.models import DispatchOffer, Order, OrderStatusHistory, Restaurant, Rider, User
from app.services.eta_service import eta_minutes

REASONS = {
    "PAYMENT_DELAY": "we have not received a successful payment confirmation yet",
    "RESTAURANT_PREPARATION_DELAY": "the restaurant is taking longer than usual to prepare it",
    "RIDER_UNAVAILABLE": "no eligible rider has been available yet",
    "DISPATCH_DELAY": "we are still waiting for a rider to accept",
    "TRAFFIC_DELAY": "the trip is taking much longer than expected, possibly due to traffic",
    "LOCATION_STALE": "we have not received a recent location from the rider",
    "UNKNOWN": "our data does not show a specific cause",
}

_PARAMS = {"type": "object", "properties": {"order_id": {"type": "string"}},
           "required": ["order_id"]}
TOOLS = [{"type": "function", "function": {"name": n, "description": d, "parameters": _PARAMS}}
         for n, d in [
             ("get_order_status", "Current status of the order"),
             ("get_rider_location", "Latest known rider position and its age"),
             ("calculate_order_eta", "Estimated minutes until delivery"),
             ("get_order_timeline", "Status changes with timestamps"),
             ("get_delay_reason", "Classified delay reason, if any")]]

SYSTEM = ("You are Tomato Live customer support. Use the tools for every fact. Never guess a "
          "status, location, time or reason. If a tool returns null, say it is unavailable. "
          "Only discuss the order id you are given. Answer in at most three short sentences.")


def gather(db: Session, order: Order) -> dict:
    rider = db.get(Rider, order.rider_id) if order.rider_id else None
    age = (utcnow() - rider.last_seen).total_seconds() if rider and rider.last_seen else None
    active = order.status not in rules.TERMINAL
    history = db.scalars(select(OrderStatusHistory).where(
        OrderStatusHistory.order_id == order.id).order_by(OrderStatusHistory.id)).all()
    facts = {
        "status": order.status,
        "minutes_in_status": (utcnow() - order.status_changed_at).total_seconds() / 60,
        "prep_minutes": db.get(Restaurant, order.restaurant_id).prep_minutes,
        "has_rider": rider is not None, "location_age_s": age,
        "has_pending_offer": db.scalar(select(DispatchOffer.id).where(
            DispatchOffer.order_id == order.id, DispatchOffer.status == "PENDING",
            DispatchOffer.expires_at > utcnow())) is not None,
        "expected_trip_minutes": order.expected_trip_minutes,
        "is_late": bool(active and order.promised_at and utcnow() > order.promised_at),
    }
    location = None
    if rider and active and rider.latitude is not None:
        location = {"latitude": rider.latitude, "longitude": rider.longitude,
                    "age_seconds": round(age)}
    return {
        "order_id": order.id, "status": order.status, "location": location,
        "eta": eta_minutes(db, order), "delay": rules.classify_delay(facts),
        "late": facts["is_late"],
        "timeline": [{"status": h.to_status, "at": h.created_at.isoformat()} for h in history],
    }


def run_tool(name: str, args: dict, f: dict) -> dict:
    if args.get("order_id") != f["order_id"]:
        return {"error": "not authorised for that order"}
    return {
        "get_order_status": {"status": f["status"]},
        "get_rider_location": {"location": f["location"]},
        "calculate_order_eta": {"eta_minutes": f["eta"]},
        "get_order_timeline": {"timeline": f["timeline"]},
        "get_delay_reason": {"delay_reason": f["delay"], "past_promised_time": f["late"],
                             "meaning": REASONS.get(f["delay"])},
    }.get(name, {"error": "unknown tool"})


def fallback(f: dict) -> str:
    text = f"Your order is {f['status'].replace('_', ' ').lower()}."
    if f["location"]:
        loc = f["location"]
        text += (f" The rider was last seen at {loc['latitude']:.4f}, {loc['longitude']:.4f}, "
                 f"{loc['age_seconds']} seconds ago.")
    elif f["status"] not in rules.TERMINAL:
        text += " A rider location is not available yet."
    if f["eta"] is not None:
        text += f" The estimated time to delivery is about {f['eta']} minutes."
    if f["delay"]:
        text += f" It may be delayed because {REASONS[f['delay']]}."
    elif f["status"] not in rules.TERMINAL:
        text += " We do not see a delay at the moment."
    return text


def _ask_llm(question: str, f: dict) -> tuple[str, list[str]]:
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Order id: {f['order_id']}\nQuestion: {question}"}]
    used = []
    for _ in range(4):
        msg = ai_provider.chat(messages, TOOLS)
        messages.append(msg)
        if not msg.get("tool_calls"):
            answer = (msg.get("content") or "").strip()
            minutes = re.findall(r"(\d+)\s*(?:-\s*)?min", answer, re.I)
            # reject ungrounded answers: no tool used, or a minute figure no tool returned
            if not answer or not used or any(m != str(f["eta"]) for m in minutes):
                raise ValueError("ungrounded answer")
            return answer, used
        for call in msg["tool_calls"]:
            name = call["function"]["name"]
            result = run_tool(name, json.loads(call["function"]["arguments"] or "{}"), f)
            used.append(name)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result)})
    raise ValueError("too many tool rounds")


def ask(db: Session, user: User, question: str, order_id: str | None) -> dict:
    mine = select(Order).where(Order.customer_id == user.id)
    if order_id:
        order = db.scalar(mine.where(Order.id == order_id))
        if order is None:  # same answer for "missing" and "someone else's"
            raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    else:
        order = db.scalar(mine.where(Order.status.not_in(list(rules.TERMINAL)))
                          .order_by(Order.created_at.desc()).limit(1)) \
            or db.scalar(mine.order_by(Order.created_at.desc()).limit(1))
    if order is None:
        return {"answer": "I could not find any orders on your account.", "order_id": None,
                "delay_reason": None, "source": "fallback", "tools_used": []}
    facts = gather(db, order)
    db.commit()  # release the connection before a slow network call
    base = {"order_id": order.id, "delay_reason": facts["delay"]}
    if ai_provider.enabled():
        try:
            answer, used = _ask_llm(question, facts)
            return {**base, "answer": answer, "source": "llm", "tools_used": used}
        except Exception as e:
            logging.getLogger("tomato").warning("AI fallback: %s", type(e).__name__)
    return {**base, "answer": fallback(facts), "source": "fallback", "tools_used": []}
