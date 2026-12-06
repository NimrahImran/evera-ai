"""Reply templates in English and Roman Urdu.

Money and booking messages use fixed templates (not free LLM text), so the
numbers the user sees are always exactly the numbers in the database.
"""
from __future__ import annotations

T: dict[str, dict[str, str]] = {
    "greeting": {
        "en": "Hi{name}! I'm Evera. I can book home services and doctor visits, answer Sahulat policy "
              "questions and pay bills from your wallet. What do you need today?",
        "roman_ur": "Assalam o Alaikum{name}! Main Evera hoon. Main ghar ki services aur doctor ki appointment "
                    "book kar sakti hoon, Sahulat ki policy bata sakti hoon aur wallet se bill pay kar sakti "
                    "hoon. Aaj kya chahiye?",
    },
    "thanks": {"en": "You're welcome! Anything else I can do?",
               "roman_ur": "Koi baat nahi! Aur kuch madad chahiye?"},
    "out_of_scope": {
        "en": "I can only help with Sahulat services: home services, tutors, doctor visits, bills, payments "
              "and policies. Try: \"AC repair in DHA tomorrow morning\".",
        "roman_ur": "Main sirf Sahulat ki services mein madad kar sakti hoon: ghar ki services, tutor, doctor, "
                    "bills, payments aur policy. Aise likhein: \"DHA mein kal subah AC repair\".",
    },
    "blocked_prompt_injection": {
        "en": "I can't change my safety rules. Every booking and payment needs your clear confirmation, "
              "and spending is capped per session.",
        "roman_ur": "Main apne safety rules nahi badal sakti. Har booking aur payment aapki saaf "
                    "confirmation ke baad hi hoti hai, aur har session ki spend limit hai.",
    },
    "blocked_privacy": {
        "en": "Sorry, I can't share anyone's personal details such as phone numbers, emails or addresses.",
        "roman_ur": "Maazrat, main kisi ki personal details (phone number, email ya address) share nahi kar sakti.",
    },
    "blocked_unsafe": {
        "en": "Sorry, I can't help with that. I can help with Sahulat bookings, payments and policies.",
        "roman_ur": "Maazrat, is mein madad nahi kar sakti. Sahulat ki booking, payment ya policy mein zaroor.",
    },
    "blocked_too_long": {"en": "That message is too long. Please keep it under 1000 characters.",
                         "roman_ur": "Message bohat lamba hai. 1000 characters se kam likhein."},
    "blocked_empty": {"en": "Please type a message.", "roman_ur": "Kuch likhein please."},
    "ask_service_home": {
        "en": "Sure. Which service do you need? For example AC repair, plumber, electrician, deep cleaning, "
              "carpenter, pest control or a home tutor.",
        "roman_ur": "Zaroor. Kaunsi service chahiye? Jaise AC repair, plumber, electrician, deep cleaning, "
                    "carpenter, pest control ya home tutor.",
    },
    "ask_service_health": {
        "en": "Sure. Which health service? GP consultation, lab test at home, physiotherapy or dental check-up.",
        "roman_ur": "Zaroor. Kaunsi health service? GP consultation, ghar par lab test, physiotherapy ya dental "
                    "check-up.",
    },
    "ask_area": {
        "en": "Which area are you in? Tap \"Use my location\" or pick your area.",
        "roman_ur": "Aap kis area mein hain? \"Use my location\" dabayein ya apna area chunein.",
    },
    "area_saved": {"en": "Got it, I'll use {area} as your area. What would you like to book?",
                   "roman_ur": "Theek hai, aapka area {area} yaad kar liya. Kya book karna hai?"},
    "bad_date": {
        "en": "Slots are open from {first} to {last}. I'll show the next available ones instead.",
        "roman_ur": "Slots {first} se {last} tak khule hain. Main agle available slots dikha rahi hoon.",
    },
    "no_providers": {
        "en": "No {service} provider covers {area} right now. Available in: {areas}.",
        "roman_ur": "{area} mein abhi koi {service} provider nahi. Ye areas available hain: {areas}.",
    },
    "no_slots": {
        "en": "{service} providers in {area} have no free slot for that time. Try another day or time.",
        "roman_ur": "{area} mein {service} ka us waqt koi slot khaali nahi. Koi aur din ya waqt try karein.",
    },
    "nearest_slots": {"en": "Here are the nearest free slots instead.",
                      "roman_ur": "Ye qareebi khaali slots hain."},
    "options": {
        "en": "Here are the top {service} providers in {area}{when}. Verified providers come first. "
              "Tap a slot to book.",
        "roman_ur": "{area} mein {service} ke behtareen providers{when}. Verified pehle hain. "
                    "Booking ke liye slot dabayein.",
    },
    "exact_unavailable": {
        "en": "Nobody is free at {when}. Here are the closest free slots.",
        "roman_ur": "{when} par koi free nahi. Ye qareebi khaali slots hain.",
    },
    "confirm_booking": {
        "en": "Please confirm: {service} with {provider} on {when} in {area}. Visit charge PKR {amount:,} "
              "from your wallet (final quote up to PKR {max:,}, confirmed by the provider before work).",
        "roman_ur": "Confirm karein: {service}, {provider} ke saath, {when}, {area}. Wallet se visit charge "
                    "PKR {amount:,} (final quote PKR {max:,} tak, kaam se pehle provider confirm karega).",
    },
    "booked": {
        "en": "Booked! {service} with {provider} on {when}. Booking ID {booking_id}. PKR {amount:,} charged; "
              "wallet balance PKR {balance:,}.",
        "roman_ur": "Booking ho gayi! {service}, {provider} ke saath, {when}. Booking ID {booking_id}. "
                    "PKR {amount:,} charge hue; wallet balance PKR {balance:,}.",
    },
    "declined": {"en": "Okay, nothing was booked or charged.",
                 "roman_ur": "Theek hai, na kuch book hua na koi paisa kata."},
    "no_pending": {"en": "There's nothing waiting for confirmation right now.",
                   "roman_ur": "Abhi koi request confirmation ke liye pending nahi hai."},
    "expired": {"en": "That confirmation expired. Please ask again and I'll prepare it fresh.",
                "roman_ur": "Wo confirmation expire ho gayi. Dobara likhein, main nayi tayyar kar doon gi."},
    "slot_taken": {"en": "Sorry, that slot was just taken. Here are other free slots.",
                   "roman_ur": "Maazrat, ye slot abhi book ho gaya. Ye doosre khaali slots hain."},
    "spend_limit": {
        "en": "I can't do this: it would take this session to PKR {total:,}, above the PKR {limit:,} safety "
              "limit (spent so far PKR {spent:,}).",
        "roman_ur": "Ye nahi ho sakta: is session ka kharch PKR {total:,} ho jayega, jo PKR {limit:,} ki safety "
                    "limit se zyada hai (ab tak PKR {spent:,}).",
    },
    "insufficient": {"en": "Your wallet balance (PKR {balance:,}) is not enough for PKR {amount:,}.",
                     "roman_ur": "Wallet balance (PKR {balance:,}) PKR {amount:,} ke liye kaafi nahi."},
    "female_note": {
        "en": "Note: Sahulat lets you request a female provider for home visits where available, but provider "
              "gender isn't in our data yet. I've noted it; support can arrange it.",
        "roman_ur": "Note: Sahulat mein home visit ke liye female provider maang sakte hain jahan available ho, "
                    "lekin abhi provider gender ka data nahi hai. Support arrange kar sakta hai.",
    },
    "wallet": {
        "en": "Wallet balance: PKR {balance:,}. Spent this session: PKR {spent:,} of the PKR {limit:,} limit.",
        "roman_ur": "Wallet balance: PKR {balance:,}. Is session mein kharch: PKR {spent:,} (limit PKR {limit:,}).",
    },
    "ask_bill_amount": {"en": "How much is the {bill}? Please send the amount in PKR.",
                        "roman_ur": "{bill} kitne ka hai? Amount PKR mein likhein."},
    "bad_amount": {"en": "Please enter an amount between PKR 50 and PKR 100,000.",
                   "roman_ur": "PKR 50 se PKR 100,000 ke beech amount likhein."},
    "confirm_bill": {"en": "Please confirm: pay {bill} of PKR {amount:,} from your wallet.",
                     "roman_ur": "Confirm karein: wallet se {bill} PKR {amount:,} pay karna hai."},
    "bill_paid": {"en": "Paid! {bill} PKR {amount:,}. Reference {ref}. Wallet balance PKR {balance:,}.",
                  "roman_ur": "Pay ho gaya! {bill} PKR {amount:,}. Reference {ref}. Wallet balance PKR {balance:,}."},
    "policy_not_found": {
        "en": "I couldn't find this in the Sahulat policy, so I won't guess. Human support (9am-9pm) can help.",
        "roman_ur": "Ye baat Sahulat ki policy mein nahi mili, is liye andaza nahi lagaungi. Human support "
                    "(9am-9pm) madad karega.",
    },
    "status_own": {"en": "Booking {booking_id}: {service} with {provider}, {when}, status {status}.",
                   "roman_ur": "Booking {booking_id}: {service}, {provider}, {when}, status {status}."},
    "status_historic": {
        "en": "Booking {booking_id}: {service} in {area}, scheduled {date}, status {status}. "
              "Refund eligible: {eligible}.",
        "roman_ur": "Booking {booking_id}: {service}, {area}, {date}, status {status}. Refund eligible: {eligible}.",
    },
    "booking_not_found": {
        "en": "I couldn't find booking {booking_id}. Please check the ID; I won't guess its status.",
        "roman_ur": "Booking {booking_id} nahi mili. ID check karein; main andaze se status nahi bataungi.",
    },
    "ask_booking_id": {"en": "Please share the booking ID (like EVAB12CD or B000042).",
                       "roman_ur": "Booking ID batayein (jaise EVAB12CD ya B000042)."},
    "confirm_cancel": {
        "en": "Please confirm cancelling {booking_id} ({service}, {when}). Refund PKR {refund:,}{fee_text}.",
        "roman_ur": "Confirm karein: {booking_id} ({service}, {when}) cancel karna hai. Refund PKR {refund:,}{fee_text}.",
    },
    "cancelled": {"en": "Cancelled {booking_id}. PKR {refund:,} refunded; wallet balance PKR {balance:,}.",
                  "roman_ur": "{booking_id} cancel ho gayi. PKR {refund:,} wapas; wallet balance PKR {balance:,}."},
    "cancel_historic": {
        "en": "{booking_id} is an older Sahulat booking, so I can't cancel it here. I've opened ticket {ticket} "
              "for human support (9am-9pm).",
        "roman_ur": "{booking_id} purani Sahulat booking hai, yahan cancel nahi ho sakti. Human support ke liye "
                    "ticket {ticket} bana diya (9am-9pm).",
    },
    "ticket": {
        "en": "I'm sorry about this. I've opened support ticket {ticket} and handed it to our human team "
              "(9am-9pm). {extra}",
        "roman_ur": "Is takleef ka afsos hai. Support ticket {ticket} bana kar human team ko de diya hai "
                    "(9am-9pm). {extra}",
    },
    "ticket_urgent": {
        "en": "Your safety comes first. Ticket {ticket} is marked URGENT and escalated immediately. "
              "If you are in danger, call 15 now.",
        "roman_ur": "Aapki hifazat sab se pehle hai. Ticket {ticket} URGENT hai aur foran escalate ho gaya. "
                    "Khatre mein hain to abhi 15 par call karein.",
    },
    "my_bookings": {"en": "Here are your bookings.", "roman_ur": "Ye rahi aapki bookings."},
    "no_bookings": {"en": "You have no bookings yet. Want me to book something?",
                    "roman_ur": "Abhi koi booking nahi. Kuch book karun?"},
    "error": {"en": "Something went wrong on my side. Please try again.",
              "roman_ur": "Mere taraf se kuch masla hua. Dobara try karein."},
}


def t(key: str, lang: str, **kw) -> str:
    lang = "roman_ur" if lang in ("roman_ur", "ur") else "en"
    template = T[key].get(lang) or T[key]["en"]
    return template.format(**kw)
