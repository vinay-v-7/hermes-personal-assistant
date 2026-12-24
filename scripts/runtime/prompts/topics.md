Suggest five writing topics for this person. Return only strict JSON, no prose around it.

Schema:
{"topics":[{"title":"...","angle":"...","why_now":"...","format":"linkedin-post|linkedin-article|medium","format_reason":"...","sources":["https://..."]}]}

Format rules:
- A single sharp insight or story is a LinkedIn post (`linkedin-post`).
- A framework or explainer for a professional audience is a LinkedIn article (`linkedin-article`).
- A deep or evergreen piece for a broader tech readership is Medium (`medium`).
- Only use formats from the allowed list in the profile block below.
- Prefer variety across the five items.
- Avoid titles that match the recent history list.
- Prefer angles that are timely relative to the recent digest titles when they fit the pillars.
- Sources must be real URLs when you have them; otherwise use an empty list.
- Plain prose in every string field. No em dashes.
