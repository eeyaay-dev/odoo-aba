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
| FIC → Odoo | SdI status and payment status (paid / partial / not paid) are read back ("FIC: refresh status"). |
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
| `aba_fic.payment_account_id` | FIC balance account used when a payment is marked paid. If empty, the first account in FIC is used. |
| `aba_fic.vat_map` | Optional JSON that overrides the VAT nature mapping, for example `{"N2.1": 44}`. |
| `aba_fic.numeration` | Optional own FIC numbering series for Odoo invoices, for example `/O/{year}`: `{year}` becomes the invoice year, so Odoo invoice 129 of 2026 is "129/O/2026" in FIC and the first of 2027 is "1/O/2027" (tested; Odoo restarts its sequence each year). Without `{year}`, `/O` gives "117/O". Recommended on ABA's account, so invoices typed by hand in FIC never share a number with Odoo invoices. Empty = FIC's default series. |
| `aba_fic.account_map` | Optional JSON `{"<Odoo bank journal code>": <FIC account id>}`: the FIC balance account is chosen from the journal that received the payment (then `payment_account_id`, then the first FIC account). |

Reading (preview, tests, supplier pull, status) works without `allow_send`.

## Rules the module follows

- **Numbering.** Odoo is the source: the Odoo sequence number is sent as the FIC number (series empty).
  FIC accepted number 104 after its own number 1 on the trial. Both systems must start a year at 1 together.
  If FIC returns a different number, the invoice chatter shows a warning.
  FIC refuses a number that already exists in the same series (error 409; tested): Odoo then shows a clear message and the invoice stays unsent. With `aba_fic.numeration` set (for example `/O`) the same number can exist in the default series and in the Odoo series (tested: 117 and 117/O).
- **VAT types.** FIC has its own VAT type ids (22% = id 0). The module reads the list and matches the rate.
  For 0% rates, FIC's list has no machine-readable nature code, so the Odoo exemption code is matched to the
  description of the FIC type:

  | Odoo code | FIC VAT type (id on the trial company) |
  |---|---|
  | N1 | Escluso Art.15 (21) |
  | N2.1 (services, art. 7 ter) | Fuori Campo IVA Art.7 ter D.P.R 633/72 (44) |
  | N2.2 | Non soggetta IVA (55) |
  | N3.1 | Non imp. art.8 DPR 633/72 (51) |
  | N4 | Esente Art.10 DPR 633/72 (46) |

  N3.2, N3.3, N5 and the reverse-charge natures N6.1 to N6.8 are matched by keyword too (N6.7 gives "R.C. art. 17/6/a-ter", id 62). OSS (N7) has no FIC equivalent. Anything else falls back to the plain 0% type and the chatter
  shows a warning: set `aba_fic.vat_map` for those. FIC ids differ per company; the module looks them up.
- **Withholding.** Mirrored from the Odoo tax (RT01/RT02). Set to 0 when the invoice has none, so FIC's
  own company default cannot add one.
- **Payment schedule.** Taken from the receivable lines (amount and due date), in the document currency.
- **Payment push.** Button "FIC: send payment" marks the FIC payments as paid with the Odoo payment date and a FIC balance account (see the parameter above). FIC refuses a paid payment without a balance account.
- **ENASARCO, split payment, stamp duty.** ENASARCO (Odoo withholding type RT04) is sent as FIC's *other withholding tax*.
  Split payment (Odoo fiscal position "Split Payment" or a "SP" tax) is sent as `use_split_payment` **and** `ei_data.vat_kind = "S"`;
  FIC ignores the flag without the "S". The Odoo stamp duty amount is sent as `stamp_duty` (informational: it does not change the total).
- **Buttons hide when done.** "FIC: send payment" disappears once FIC shows the invoice as paid; "FIC: send to SdI" disappears once FIC reports it sent, in process or accepted.
- **Foreign currency.** The exchange rate of the Odoo invoice is sent; payments use the document currency.
- **Credit notes.** Created as `credit_note`; FIC numbers them in their own series. The text
  "Nota di credito a storno della fattura ..." is added as the visible subject.
- **Supplier pull.** Skips documents already pulled (by FIC id). Taxes (VAT and a 20% withholding) are guessed from the amounts;
  nothing is posted automatically.
- FIC buttons and actions exist only for customer invoices and credit notes.

## Files

- `models/fic_api.py` — API client (token and company from system parameters, guarded writes).
- `models/account_move.py` — payload, buttons, status and payment sync.
- `models/fic_connection.py` — admin screen: fetch company, tests, supplier pull.
- `models/res_partner.py` — `fic_client_id` cache.
- `views/` — buttons and tab on the invoice, the admin screen and its menu.
- `security/ir.model.access.csv` — the admin screen is for administrators only.

## Tested on the trial company (staging, 13-14 Dec 2026, version 0.5.2)

- Token, company lookup, connection test, VAT type list (needs the *Impostazioni: Lettura* permission).
- Customer invoice created in FIC with Odoo's own number (FIC accepted 104 after its own 1), the right VAT type id,
  the payment schedule and no unwanted withholding.
- Customer lookup by VAT and creation (needs *Clienti: Accesso completo*); a second invoice reuses the same customer.
- Credit note (own FIC numbering, same customer, amounts mirror the original).
- Exempt invoice, nature N2.1: FIC type 44 chosen.
- Invoice with 20% withholding: FIC shows 20 withholding and 102 due, as Odoo.
- Invoice in USD: FIC shows 122 USD with an exchange rate.
- Payment push: FIC payment became paid on the Odoo date, on a balance account.
- ENASARCO 8.5%: FIC total 113.50, same as Odoo. Stamp duty: FIC shows 2. Reverse charge N6.7: FIC type 62.
- Split payment (after declaring VAT kind "S"): 100 to pay on 122 gross, same as Odoo.
- Payment status read back from FIC: paid and not paid shown correctly on the invoice.
- FIC balance account chosen from `aba_fic.account_map` for a journal, with fallback.
- Supplier document pulled as a draft vendor bill (supplier, date, reference, amount, due date); running it twice
  does not duplicate.

## Not proven yet

- **Real SdI sending** and the SdI status read-back: needs an active FIC license (the trial answers "service not active").
- Withholding on supplier documents pulled from FIC: coded, not tested (needs a real expense with withholding).
- Pension-fund types other than INPS (TC22) and the generic "cassa" path were tested with one example (TC01); reverse-charge natures other than N6.7 are mapped by keyword, not tested.
- OSS (N7): no FIC type, falls back to plain 0% with a warning.
- Credit note link: sent as `ei_raw` (DatiFattureCollegate with the original number and date). FIC accepts and stores it; whether it appears in the final XML could not be checked, because the XML needs e-invoicing active (paid plan). The visible subject line also names the original invoice.
- Supplier documents with real e-invoice data (XML): not mapped.

## Version history

| Version | Change |
|---|---|
| 0.2 | Company lookup, connection test, supplier pull, invoice buttons |
| 0.3 | Odoo number sent to FIC, FIC customer link and creation, VAT guess on pulled bills |
| 0.4 | VAT nature mapping, foreign currency, credit note reference, payment push |
| 0.4.1-0.4.3 | Payment account, balance accounts path, fix for a crash when passing VAT warnings |
| 0.5.7 | `{year}` placeholder in the own numbering series, as Ruggeri asked (tested on the trial: 129/O/2026 and 1/O/2027) |
| 0.5.6 | Optional own numbering series (aba_fic.numeration) and a clear message when FIC already has the number (tested on the trial) |
| 0.5.5 | Pension fund type sent as ei_cassa_type (tested TC01); credit note link sent as ei_raw (accepted by FIC, XML not checked) |
| 0.5.4 | FIC balance account chosen from the payment's own journal when the payment is still in process (before bank reconciliation); two-account mapping tested |
| 0.5.3 | Pension-fund lines (INPS TC22 as FIC rivalsa, other funds as cassa) were read as the VAT rate; fixed and tested (totals equal) |
| 0.5.0-0.5.2 | Stamp duty, split payment (VAT kind S), ENASARCO, N6.x natures, FIC account by journal, FIC payment status, withholding on pulled bills, buttons hide when done |

## Before go-live on ABA's real account

1. Francesco confirms the route (FIC stays the SdI channel).
2. New token for ABA's company with the minimum permissions above; revoke the trial token and delete the trial company.
3. One supervised first invoice: create in FIC, dry-run SdI, then a real send, with Ruggeri or Francesco aware.
4. Set `aba_fic.numeration` (for example `/O`) so Odoo invoices have their own series in FIC; Ruggeri and Francesco agree on it. Invoices made by hand in FIC stay possible, but they must also be entered in Odoo (a weekly check of FIC invoices not coming from Odoo is planned).
5. Decide who checks pulled supplier bills and how often.
6. Keep `aba_fic.allow_send` off until the above is done.
