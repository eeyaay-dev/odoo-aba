from odoo import _, models
from odoo.exceptions import AccessError


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def write(self, vals):
        """Products that are not sold can be edited by everybody with product rights (expense types,
        purchase-only products). Only the catalog manager can make a product sellable, otherwise a
        new product could slip into the sales catalog without Andrea."""
        if vals.get("sale_ok") and not self.env.su and not self.env.user.has_group("aba_sales.group_catalog_manager"):
            if any(not product.sale_ok for product in self):
                raise AccessError(_("Solo il Gestore del catalogo può rendere vendibile un prodotto."))
        return super().write(vals)
