# Judging Access

## Dial-in

- **Number:** `+1-XXX-XXX-XXXX` *(fill in before submission)*
- **Hours:** 24/7 through Feb 19, 2027

## What to try

1. "I want a refund for order 123"
2. "My account was wrongly banned"
3. "I want to talk to a human"
4. Press DTMF digits when prompted for account ID

## Test data

| Scenario | Test order | Expected outcome |
|---|---|---|
| Eligible refund | `o-eligible-001` | Approved, Stripe refund issued, Zendesk ticket solved |
| Out of window | `o-expired-002` | Denied with spoken trace, Linear issue created |
| High value | `o-high-003` | Escalated to human |
| Dispute active | `o-dispute-004` | Blocked with spoken trace |

## Test credentials

- **Zendesk:** *(fill in)*
- **Stripe dashboard:** test mode, key in `.env`
- **Linear:** *(fill in)*

## If the line is dead

Email `YOUR_EMAIL` — we'll restore it within 1 hour.
