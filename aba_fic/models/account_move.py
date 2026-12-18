import json

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    fic_document_id = fields.Char("FIC document id", copy=False, readonly=True, index=True)
    fic_number = fields.Char("FIC number", copy=False, readonly=True)
    fic_ei_status = fields.Char("FIC e-invoice status", copy=False, readonly=True)
    fic_payment_status = fields.Char("FIC payment status", copy=False, readonly=True)

    # --- payload ------------------------------------------------------------
    @staticmethod
    def _fic_vat_rate(tax):
        """VAT percentage of a tax; for a group (split payment) the positive child."""
        if tax.amount_type == "group":
            return max(tax.children_tax_ids.mapped("amount") or [0.0])
        return tax.amount

    def _fic_prepare_payload(self):
        """Build the FIC 'data' body for this invoice.

        UNVERIFIED against live FIC until tested on the trial company: the vat
        shape in items_list, payment_method and ei_data may need adjusting.
        """
        self.ensure_one()
        if self.move_type not in ("out_invoice", "out_refund"):
            raise UserError(_("Only customer invoices and credit notes can go to FIC."))
        partner = self.partner_id.commercial_partner_id
        country = partner.country_id
        items = []
        vat_ids = {}
        warnings = []
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
            vat_tax = line.tax_ids.filtered(
                lambda tx: not tx.l10n_it_withholding_type and not tx.l10n_it_pension_fund_type and tx.amount >= 0)[:1]
            vat = self._fic_vat_rate(vat_tax) if vat_tax else 0.0
            nature = vat_tax.l10n_it_exempt_reason or None
            key = (vat, nature)
            if key not in vat_ids:
                vat_ids[key] = self.env["aba.fic.api"].fic_vat_id(vat, nature)
                if nature and not vat_ids[key][1]:
                    warnings.append(_("VAT nature %(n)s could not be matched to a Fatture in Cloud VAT type: the plain %(r)s%% type was used. Set aba_fic.vat_map.", n=nature, r=vat))
            vat_dict = {"value": vat}
            if vat_ids[key][0] is not None:
                vat_dict["id"] = vat_ids[key][0]
            items.append({
                "name": line.name or (line.product_id.display_name or ""),
                "qty": line.quantity,
                "net_price": line.price_unit * (1 - (line.discount or 0.0) / 100.0),
                "vat": vat_dict,
            })
        entity = {
            "name": partner.name,
            "vat_number": (partner.vat or "").replace(" ", ""),
            "tax_code": partner.l10n_it_codice_fiscale or "",
            "address_street": partner.street or "",
            "address_postal_code": partner.zip or "",
            "address_city": partner.city or "",
            "address_province": partner.state_id.code or "",
            "country": "Italia" if country.code == "IT" else (country.name or ""),
            "e_invoice": True,
            "ei_code": partner.l10n_it_pa_index or "0000000",
            "certified_email": partner.l10n_it_pec_email or "",
        }
        # Withholding tax: mirror the Odoo invoice (zero when it has none), so FIC
        # does not apply its own company default.
        withholding = 0.0
        for tax in self.invoice_line_ids.tax_ids:
            if tax.l10n_it_withholding_type in ("RT01", "RT02") and tax.amount < 0:
                withholding = abs(tax.amount)
                break
        currency = {"id": self.currency_id.name}
        if self.currency_id != self.company_id.currency_id:
            currency["exchange_rate"] = "%.5f" % (self.invoice_currency_rate or 1.0)
        reference = ""
        if self.move_type == "out_refund" and self.reversed_entry_id:
            orig = self.reversed_entry_id
            reference = _("Nota di credito a storno della fattura %(n)s del %(d)s",
                          n=orig.fic_number or orig.name, d=orig.invoice_date or "")
        # ENASARCO (other withholding), split payment and stamp duty.
        enasarco = 0.0
        for tax in self.invoice_line_ids.tax_ids:
            if tax.l10n_it_withholding_type == "RT04" and tax.amount < 0:
                enasarco = abs(tax.amount)
                break
        # Pension fund contributions charged on top (INPS rivalsa TC22, other funds as "cassa").
        rivalsa = cassa = 0.0
        cassa_type = ""
        for tax in self.invoice_line_ids.tax_ids:
            if tax.l10n_it_pension_fund_type and tax.amount > 0 and tax.l10n_it_pension_fund_type != "TC07":
                cassa_type = tax.l10n_it_pension_fund_type
                if tax.l10n_it_pension_fund_type == "TC22":
                    rivalsa = tax.amount
                else:
                    cassa = tax.amount
        split = bool(self.fiscal_position_id and "split" in (self.fiscal_position_id.name or "").lower()) or any(
            " SP" in (tx.name or "") for tx in self.invoice_line_ids.tax_ids)
        # Payment schedule from the receivable lines (due date and amount); FIC
        # refuses documents whose payments do not add up to the amount due.
        payments = []
        for rec in self.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable"):
            payments.append({
                "amount": abs(rec.amount_currency),
                "due_date": fields.Date.to_string(rec.date_maturity or self.invoice_date_due or self.invoice_date),
                "status": "not_paid",
            })
        ei_raw = {}
        if self.move_type == "out_refund" and self.reversed_entry_id:
            orig = self.reversed_entry_id
            ei_raw = {"FatturaElettronicaBody": {"DatiGenerali": {"DatiFattureCollegate": {
                "IdDocumento": str(orig.fic_number or orig.sequence_number or orig.name),
                "Data": fields.Date.to_string(orig.invoice_date) if orig.invoice_date else ""}}}}
        return {
            "__warnings": warnings,
            "type": "invoice" if self.move_type == "out_invoice" else "credit_note",
            "entity": entity,
            "date": fields.Date.to_string(self.invoice_date or fields.Date.context_today(self)),
            "currency": currency,
            "language": {"code": "it", "name": "Italiano"},
            "items_list": items,
            "visible_subject": reference,
            "withholding_tax": withholding,
            "other_withholding_tax": enasarco,
            "rivalsa": rivalsa,
            "cassa": cassa,
            **({"ei_cassa_type": cassa_type} if cassa and cassa_type else {}),
            "use_split_payment": split,
            "stamp_duty": self.l10n_it_stamp_duty or 0.0,
            "payments_list": payments,
            "e_invoice": True,
            **({"ei_raw": ei_raw} if ei_raw else {}),
            "ei_data": dict({"payment_method": self.l10n_it_payment_method or "MP05"},
                            **({"vat_kind": "S"} if split else {})),
        }

    # --- buttons ------------------------------------------------------------
    def _fic_check_customer_document(self):
        for move in self:
            if move.move_type not in ("out_invoice", "out_refund"):
                raise UserError(_("%s is not a customer invoice or credit note.", move.display_name))

    def action_fic_preview(self):
        """Show the payload that would be sent. Sends nothing."""
        for move in self:
            payload = move._fic_prepare_payload()
            warnings = payload.pop("__warnings", [])
            text = json.dumps(payload, ensure_ascii=False, indent=1)
            move.message_post(body=Markup("%s<pre>%s</pre>%s") % (
                _("FIC payload preview (nothing sent):"), text, " ".join(warnings)))
        return True

    def action_fic_send(self):
        """Create the document in FIC (FIC assigns the legal number)."""
        api = self.env["aba.fic.api"]
        for move in self:
            if move.fic_document_id:
                raise UserError(_("%s is already in Fatture in Cloud.", move.name))
            if move.state != "posted":
                raise UserError(_("Post the invoice before sending it to Fatture in Cloud."))
            payload = move._fic_prepare_payload()
            warnings_list = payload.pop("__warnings", [])
            partner = move.partner_id.commercial_partner_id
            # Link the invoice to the client card in FIC (create the client if it does not exist yet).
            client_id = partner.fic_client_id or api.find_client_id(partner.vat)
            if not client_id:
                client_id = api.create_client(dict(payload["entity"]))
            if client_id:
                partner.sudo().fic_client_id = str(client_id)
                payload["entity"]["id"] = int(client_id)
            # One number everywhere: send Odoo's own progressive number to FIC.
            # Optional own series (system parameter aba_fic.numeration, e.g. "/O"): Odoo invoices
            # get their own FIC numbering, so invoices typed by hand in FIC never share a number.
            numeration = (self.env["ir.config_parameter"].sudo().get_param("aba_fic.numeration") or "").strip()
            # "{year}" in the parameter becomes the invoice year, e.g. "/O/{year}" gives 12/O/2027.
            numeration = numeration.replace("{year}", str((move.invoice_date or fields.Date.context_today(move)).year))
            if move.sequence_number:
                payload["number"] = move.sequence_number
                payload["numeration"] = numeration
            try:
                data = api.create_issued_document(payload).get("data") or {}
            except UserError as err:
                if "stesso numero" in str(err):
                    raise UserError(_(
                        "Fatture in Cloud already has a document with number %(n)s%(s)s. Someone created it by hand in FIC. "
                        "Set the system parameter aba_fic.numeration (for example /O) so Odoo invoices use their own series.",
                        n=move.sequence_number, s=numeration)) from err
                raise
            doc_id = data.get("id")
            if not doc_id:
                raise UserError(_("Fatture in Cloud answered without a document id: %s", data))
            number = f"{data.get('number', '')}{data.get('numeration') or ''}"
            move.write({"fic_document_id": str(doc_id), "fic_number": number})
            warning = ""
            if move.sequence_number and str(data.get("number")) != str(move.sequence_number):
                warning = _(" WARNING: FIC number %(f)s differs from the Odoo number %(o)s.",
                            f=data.get("number"), o=move.sequence_number)
            for w in warnings_list:
                warning += " " + w
            move.message_post(body=_("Created in Fatture in Cloud: document %(id)s, number %(num)s.",
                                     id=doc_id, num=number) + warning)
        return True

    def action_fic_send_sdi(self):
        """Ask FIC to send the e-invoice to SdI (dry run unless aba_fic.sdi_dry_run is 0)."""
        self._fic_check_customer_document()
        api = self.env["aba.fic.api"]
        dry = api._icp().get_param("aba_fic.sdi_dry_run") != "0"
        for move in self:
            if not move.fic_document_id:
                raise UserError(_("Create the document in Fatture in Cloud first."))
            api.send_e_invoice(move.fic_document_id, dry_run=dry)
            move.message_post(body=_("Sent to SdI through Fatture in Cloud (%s).",
                                     _("dry run, nothing really sent") if dry else _("real sending")))
        return True

    def _fic_last_payment_date(self):
        self.ensure_one()
        rec_lines = self.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        partials = rec_lines.matched_debit_ids | rec_lines.matched_credit_ids
        dates = [d for d in partials.mapped("max_date") if d]
        return fields.Date.to_string(max(dates) if dates else fields.Date.context_today(self))

    def _fic_payment_journal_code(self):
        """Code of the bank or cash journal that received the payment of this invoice."""
        self.ensure_one()
        # A registered payment that is still "in process" has no link to the bank line yet:
        # its own journal says where the money went.
        for payment in self.matched_payment_ids:
            if payment.journal_id.type in ("bank", "cash"):
                return payment.journal_id.code
        rec_lines = self.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        partials = rec_lines.matched_debit_ids | rec_lines.matched_credit_ids
        for partial in partials:
            for line in (partial.debit_move_id | partial.credit_move_id):
                if line.move_id != self and line.journal_id.type in ("bank", "cash"):
                    return line.journal_id.code
        return None

    def action_fic_sync_payment(self):
        """Mark the FIC document as paid when the Odoo invoice is paid (guarded)."""
        self._fic_check_customer_document()
        api = self.env["aba.fic.api"]
        for move in self.filtered("fic_document_id"):
            if move.payment_state not in ("paid", "in_payment"):
                raise UserError(_("%s is not paid in Odoo.", move.name))
            doc = api.get_issued_document(move.fic_document_id).get("data") or {}
            paid_date = move._fic_last_payment_date()
            account_id = api.fic_default_payment_account(move._fic_payment_journal_code())
            payments = [{
                "id": p.get("id"), "amount": p.get("amount"), "due_date": p.get("due_date"),
                "status": "paid", "paid_date": paid_date, "payment_account": {"id": account_id},
            } for p in doc.get("payments_list") or []]
            api.update_issued_document(move.fic_document_id, {"payments_list": payments})
            move.fic_payment_status = "paid"
            move.message_post(body=_("Payment status sent to Fatture in Cloud (paid on %s).", paid_date))
        return True

    def action_fic_refresh_status(self):
        """Read the SdI status back from FIC."""
        self._fic_check_customer_document()
        api = self.env["aba.fic.api"]
        for move in self.filtered("fic_document_id"):
            data = api.get_issued_document(move.fic_document_id).get("data") or {}
            move.fic_ei_status = data.get("ei_status") or ""
            statuses = {p.get("status") for p in data.get("payments_list") or []}
            move.fic_payment_status = ("paid" if statuses == {"paid"} else
                                       "not_paid" if statuses <= {"not_paid"} else "partial")
        return True
