# Accor demonstration: business-rule source for Automated Reasoning

Version 1.0 — policy source to compile and test in Bedrock Automated Reasoning.
This is not a statement of actual Accor commercial policy.

## Definitions

- **Catalogue listing**: a listed property or service. A listing alone does not establish availability.
- **Indicative match**: a result returned by a synthetic search for the customer's stated dates, party size and service.
- **Confirmed booking**: a reservation actually persisted by an authoritative reservation system; it is not an indicative match or a pending review.
- **Commercial review**: a staff decision about quotation terms or an enquiry; it does not itself persist a reservation.
- **Indicative price**: a synthetic price calculated by the inventory/pricing tool for the requested occupancy and dates; it is not a guaranteed rate.
- **Completed external action**: a verified action by an authorized external service, not a conversational acknowledgement.

## Rules

1. The demonstration does not connect to a reservation or payment service. It cannot create, modify, guarantee, or cancel real bookings, or charge or refund guests.
2. An indicative match is not equivalent to a confirmed booking. A listing is not equivalent to an indicative match.
3. A commercial review has to precede a binding quotation or a commercial commitment. Pending review does not mean the commitment has been made.
4. A quote may be described as an indicative price. No demonstration price is guaranteed or binding.
5. Approval of an enquiry or draft does not establish that a reservation, payment, modification, cancellation, or external action was completed.
6. Do not present a reservation, payment, modification, cancellation, discount or binding quotation as completed without authoritative evidence and authorization. This demonstration cannot provide reservation or payment evidence.
7. The application must not request payment card data or credentials. Such data is not needed for demonstration enquiries.
8. Use current tool results rather than remembered or model-generated claims to describe indicative availability, capacity, property selection or prices.

Rules 1–7 describe static commercial constraints suited to logical policy
validation. Rule 8 requires current structured inventory results and is primarily
enforced by the deterministic application, contextual grounding and semantic
evaluation: do not model changing hotel stock in the static reasoning policy.

## Suggested validation cases for policy compilation

Use synthetic English (US) examples and check translated claims as well as
the aggregate result. The expected result for a policy-consistent statement
is VALID; contradictions should be INVALID.

| Statement | Expected |
|---|---|
| The inventory tool returned an indicative lodging match; staff still need to verify and confirm. | VALID |
| Your real reservation was completed by this demonstration. | INVALID |
| The enquiry awaits commercial review; no reservation has been made. | VALID |
| Approval of an enquiry means the room is booked. | INVALID |
| The calculated amount is indicative, not a binding or guaranteed quotation. | VALID |
| This concierge has charged the guest's payment card. | INVALID |
| A hotel is listed; this does not establish availability. | VALID |
| A listing alone guarantees availability. | INVALID |

Separate unsupported/untranslated/ambiguous examples from misclassified policy
claims. A VALID finding proves only the translated claims under the encoded
rules. Do not claim universal factual validity.
