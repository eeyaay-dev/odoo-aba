# aba_fic — Odoo ↔ Fatture in Cloud (FIC) link

Our own connector between Odoo 19 and the Fatture in Cloud API v2, built for ABA Web Agency.
Customer invoices are prepared in Odoo and created in FIC, which keeps the SdI channel. Supplier
documents received in FIC can be pulled into Odoo as draft bills.

**Status: tested on a FIC trial company on staging only. Never used on ABA's real FIC account.**
No secret is stored in this repository.

## What it does

| Direction | What happens |
|---|---|
| Odoo → FIC | A posted customer invoice or credit note is created as a document in FIC (button "FIC: create document"). Odoo's own invoice number is sent, so the number is the same in both systems. |
| Odoo → FIC | The customer is looked up in FIC by VAT number, reused if found, created if not (client link). |
| Odoo → FIC | Optional: the document is sent to SdI through FIC ("FIC: send to SdI", dry run by default). |
| Odoo → FIC | Optional: payment status is pushed when the Odoo invoice is paid ("FIC: send payment"). |
| FIC → Odoo | SdI status is read back ("FIC: refresh status"). |
| FIC → Odoo | Supplier documents are pulled as **draft** vendor bills (screen *Accounting > Configuration > Fatture in Cloud*, button "Pull supplier documents"). A person checks taxes and posts them. |

## Setup (per database)

1. In FIC: *Settings > Developers*: create a private application, enable the personal token.
2. In FIC: *Settings > Connected applications*: create the token with these permissions only
   - **Accesso completo:** Clienti, Fatture, Note di credito
   - **Lettura:** Fornitori, Fatture ricevute, Acquisti, Autofatture, **Impostazioni** (needed to read FIC's VAT types)
   - everything else: Nessun accesso
3. In Odoo (developer mode): *Settings > Technical > System Parameters*, create
   - `aba_fic.access_token` = the token (never in chat, email or git)
   - `aba_fic.company_id` = filled by the screen *Accounting > Configuration > Fatture in Cloud*, button **Fetch company**
4. Use **Test connection** and **Check VAT types** on that screen to verify the token.

## Safety switches (system parameters)

| Parameter | Effect |
|---|---|
| `aba_fic.allow_send` | Must be `1` for anything to be **created or changed** in FIC. Missing = nothing is written. |
| `aba_fic.sdi_dry_run` | The SdI call is a dry run unless this is `0`. |

Reading (preview, tests, supplier pull, status) works without `allow_send`.

## Rules the module follows

- **Numbering.** Odoo is the source: the Odoo sequence number is sent as the FIC number (series empty).
  FIC accepted number 104 after its own number 1 on the trial. Both systems must start a year at 1 together.
  If FIC returns a different number, the invoice chatter shows a warning.
- **VAT types.** FIC has its own VAT type ids (22% = id 0). The module reads the list and matches
  the rate and, for 0% rates, the legal nature (N1, N2.1, N3.2, ... from the Odoo tax).
- **Withholding.** Mirrored from the Odoo tax (RT01/RT02). Set to 0 when the invoice has none, so FIC's
  own company default cannot add one.
- **Payment schedule.** Taken from the receivable lines (amount and due date), in the document currency.
- **Credit notes.** Created as `credit_note`; FIC numbers them in their own series. The text
  "Nota di credito a storno della fattura ..." is added as the visible subject.
- **Supplier pull.** Skips documents already pulled (by FIC id). Taxes are guessed from VAT amount / net;
  nothing is posted automatically.
- FIC buttons and actions exist only for customer invoices and credit notes.

## Files

- `models/fic_api.py` — API client (token and company from system parameters, guarded writes).
- `models/account_move.py` — payload, buttons, status and payment sync.
- `models/fic_connection.py` — admin screen: fetch company, tests, supplier pull.
- `models/res_partner.py` — `fic_client_id` cache.
- `views/` — buttons and tab on the invoice, the admin screen and its menu.
- `security/ir.model.access.csv` — the admin screen is for administrators only.

## Tested on the trial company (staging, Dec 2026)

Token and company lookup; connection test; VAT types; customer invoice with Odoo number, VAT id, payment
schedule and no unwanted withholding; customer lookup/creation with no duplicates; credit note;
supplier document pulled as a draft bill.

## Not proven yet

- **Real SdI sending** and the status read-back: needs an active FIC license (trial answers "service not active").
- Exempt and reverse-charge natures, payment push, withholding on an invoice, foreign currency: code written,
  to be tested (see the test list in `docs/`).
- ENASARCO and pension-fund lines are not mapped.
- Link between a credit note and its original invoice beyond the visible subject text.
- Payment status coming *back* from FIC into Odoo.

## Before go-live on ABA's real account

1. Francesco confirms the route (FIC stays the SdI channel).
2. New token for ABA's company with the minimum permissions above; revoke the trial token and delete the trial company.
3. One supervised first invoice: create in FIC, dry-run SdI, then a real send, with Ruggeri or Francesco aware.
4. Odoo and FIC both start the year at number 1; nobody issues 2027 invoices by hand in FIC.
5. Decide who checks pulled supplier bills and how often.
6. Keep `aba_fic.allow_send` off until the above is done.
