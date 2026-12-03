from .common import AbaSalesCommon


class TestInvoiceNote(AbaSalesCommon):
    """The quote terms (order note) must stay on the quote and not be printed on invoices."""

    QUOTE_TERMS = "<p>Il presente preventivo è regolato dal Contratto. Condizioni contrattuali Art. 2</p>"

    def test_prepare_invoice_has_empty_narration(self):
        order = self._order()
        order.note = self.QUOTE_TERMS
        vals = order._prepare_invoice()
        self.assertIn("narration", vals)
        self.assertFalse(vals["narration"], "the quote terms must not be copied onto the invoice")

    def test_order_keeps_its_note(self):
        order = self._order()
        order.note = self.QUOTE_TERMS
        order._prepare_invoice()
        self.assertIn("Condizioni contrattuali", order.note, "the quote keeps its terms")
