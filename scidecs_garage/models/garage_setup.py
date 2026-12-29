# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .compat import QTY_DIGITS


class GaragePackage(models.Model):
    _name = "garage.package"
    _description = "Service package"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, index=True)
    line_ids = fields.One2many("garage.package.line", "package_id", string="Items", copy=True)


class GaragePackageLine(models.Model):
    _name = "garage.package.line"
    _description = "Service package: item"
    _order = "sequence, id"

    package_id = fields.Many2one("garage.package", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", string="Part or Labour", required=True)
    quantity = fields.Float(default=1, digits=QTY_DIGITS)


class GarageChecklist(models.Model):
    _name = "garage.checklist"
    _description = "Inspection checklist"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    point_ids = fields.One2many("garage.checklist.point", "checklist_id", string="Points", copy=True)
    point_count = fields.Integer(compute="_compute_point_count", string="Number of Points")

    @api.depends("point_ids")
    def _compute_point_count(self):
        for checklist in self:
            checklist.point_count = len(checklist.point_ids)


class GarageChecklistPoint(models.Model):
    _name = "garage.checklist.point"
    _description = "Inspection checklist: point"
    _order = "sequence, id"

    checklist_id = fields.Many2one("garage.checklist", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Point", required=True, translate=True)
    area = fields.Char(translate=True, help="For example Brakes or Lights.")
    product_id = fields.Many2one("product.product", string="Usual Repair", help="Offered in the estimate when this point is not good.")
