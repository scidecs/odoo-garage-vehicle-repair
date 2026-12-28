# -*- coding: utf-8 -*-
from odoo.fields import Command

from ..models.compat import OWN_GROUPS_FIELD, storable_values


class GarageMixin:
    """One garage with an advisor, a technician and a manager, a stocked part and labour."""

    @classmethod
    def _set_up_garage(cls):
        env = cls.env
        cls.company = env.company
        cls.advisor = cls._user("advisor", "scidecs_garage.group_garage_advisor")
        cls.technician = cls._user("technician", "scidecs_garage.group_garage_technician")
        cls.manager = cls._user("manager", "scidecs_garage.group_garage_manager")
        cls.outsider = cls._user("outsider")
        cls.owner = env["res.partner"].create({"name": "Nadia Rahman", "email": "nadia@example.com", "phone": "555 0101"})
        cls.tax = env["account.tax"].create({"name": "Garage 10%", "amount": 10, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.pads = env["product.product"].create(dict(storable_values(env), name="Brake pads", list_price=80, standard_price=50, taxes_id=[Command.set(cls.tax.ids)]))
        cls.wipers = env["product.product"].create(dict(storable_values(env), name="Wiper blades", list_price=20, standard_price=8, taxes_id=[Command.set(cls.tax.ids)]))
        cls.labour = env["product.product"].create({"name": "Labour hour", "type": "service", "list_price": 40, "standard_price": 15, "taxes_id": [Command.set(cls.tax.ids)]})
        cls.warehouse = env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1)
        env["stock.quant"]._update_available_quantity(cls.pads, cls.warehouse.lot_stock_id, 5)
        cls.make = env["garage.make"].create({"name": "Test Make", "model_ids": [Command.create({"name": "City"})]})
        cls.vehicle = env["garage.vehicle"].create({"plate": "MH 12-AB 1234", "partner_id": cls.owner.id, "make_id": cls.make.id,
                                                    "model_id": cls.make.model_ids.id, "odometer": 40000})

    @classmethod
    def _user(cls, name, *groups, companies=None):
        companies = companies or cls.env.company
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": name.title(), "login": "garage_%s" % name, "password": "garage_%s" % name, "email": "%s@example.com" % name,
            "company_id": companies[0].id, "company_ids": [Command.set(companies.ids)],
            OWN_GROUPS_FIELD: [Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])]})

    def _job(self, *products, user=None, **vals):
        job = self.env["garage.job"].with_user(user or self.advisor).create(dict({"vehicle_id": self.vehicle.id, "request": "Brakes squeal"}, **vals))
        for product in products:
            self.env["garage.job.line"].with_user(user or self.advisor).create({"job_id": job.id, "product_id": product.id})
        return job

    def _stock(self, product):
        product.invalidate_recordset()
        return product.with_context(location=self.warehouse.lot_stock_id.id).qty_available
