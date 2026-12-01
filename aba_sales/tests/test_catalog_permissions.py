from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import AbaSalesCommon


@tagged("post_install", "-at_install")
class TestCatalogPermissions(AbaSalesCommon):

    def test_salesman_can_read_but_not_change_products(self):
        product = self.product.with_user(self.salesman)
        self.assertEqual(product.name, "ABA Test Service")
        with self.assertRaises(AccessError):
            product.write({"list_price": 1.0})
        with self.assertRaises(AccessError):
            self.env["product.template"].with_user(self.salesman).create({"name": "Nope", "type": "service"})
        with self.assertRaises(AccessError):
            product.product_tmpl_id.unlink()

    def test_salesman_cannot_change_categories_or_attributes(self):
        with self.assertRaises(AccessError):
            self.env["product.category"].with_user(self.salesman).create({"name": "Nope"})
        with self.assertRaises(AccessError):
            self.env["product.attribute"].with_user(self.salesman).create({"name": "Nope"})

    def test_catalog_manager_can_change_products(self):
        product = self.product.with_user(self.andrea)
        product.write({"list_price": 1200.0})
        self.assertEqual(product.list_price, 1200.0)
        categ = self.env["product.category"].with_user(self.andrea).create({"name": "Nuova categoria"})
        self.assertTrue(categ)

    def test_salesman_can_still_sell(self):
        """Creating and confirming a quotation must keep working for a salesperson."""
        order = self._order()
        order.action_confirm()
        self.assertEqual(order.state, "sale")

    # ---- products that are not sold stay editable (expense types, purchase-only products)
    def _non_sold_vals(self, name="ZZ Carburante"):
        return {"name": name, "type": "service", "sale_ok": False, "purchase_ok": True, "list_price": 0.0}

    def test_expense_user_can_manage_non_sold_products(self):
        Template = self.env["product.template"].with_user(self.expense_user)
        product = Template.create(self._non_sold_vals())
        product.write({"name": "ZZ Carburante 40%", "standard_price": 5.0})
        self.assertEqual(product.name, "ZZ Carburante 40%")
        product.unlink()

    def test_expense_user_cannot_create_a_sold_product(self):
        with self.assertRaises(AccessError):
            self.env["product.template"].with_user(self.expense_user).create(
                {"name": "ZZ vendibile", "type": "service", "sale_ok": True, "list_price": 10.0})

    def test_expense_user_still_cannot_edit_a_sold_product(self):
        with self.assertRaises(AccessError):
            self.product.with_user(self.expense_user).write({"list_price": 1.0})

    def test_expense_user_cannot_make_a_product_sellable(self):
        product = self.env["product.template"].with_user(self.expense_user).create(self._non_sold_vals("ZZ Hotel"))
        with self.assertRaises(AccessError):
            product.write({"sale_ok": True})
        self.assertFalse(product.sale_ok)

    def test_catalog_manager_can_make_a_product_sellable(self):
        product = self.env["product.template"].with_user(self.andrea).create(self._non_sold_vals("ZZ Pasti"))
        product.write({"sale_ok": True})
        self.assertTrue(product.sale_ok)

    def test_variants_follow_the_same_rule(self):
        variant = self.env["product.template"].with_user(self.expense_user).create(self._non_sold_vals("ZZ Parcheggio")).product_variant_id
        variant.write({"standard_price": 2.0})
        with self.assertRaises(AccessError):
            self.product.with_user(self.expense_user).write({"standard_price": 2.0})

