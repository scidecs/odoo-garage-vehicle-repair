# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .compat import QTY_DIGITS, is_stocked, move_uom_field, refuse_values, without_defaults

ADVISOR, MANAGER = "scidecs_garage.group_garage_advisor", "scidecs_garage.group_garage_manager"
PRICE_FIELDS = {"price_unit", "discount", "tax_ids", "decision", "kind"}
OWN_STEPS = {"fitted", "decided_by", "decided_on", "offered_from_id", "offered_again_ids", "move_ids", "invoice_line_ids"}
WHAT = {"product_id", "name", "quantity", "price_unit", "discount", "tax_ids", "kind"}


class GarageJobLine(models.Model):
    _name = "garage.job.line"
    _description = "Job card: item"
    _order = "job_id, sequence, id"

    job_id = fields.Many2one("garage.job", required=True, ondelete="cascade", index=True)
    job_state = fields.Selection(related="job_id.state")
    company_id = fields.Many2one(related="job_id.company_id", store=True, index=True)
    vehicle_id = fields.Many2one(related="job_id.vehicle_id", store=True, index=True)
    make_id = fields.Many2one(related="job_id.make_id", store=True)
    currency_id = fields.Many2one(related="job_id.currency_id")
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", string="Part or Labour", domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    kind = fields.Selection([("part", "Part"), ("labour", "Labour")], compute="_compute_kind", store=True, readonly=False, required=True, precompute=True)
    name = fields.Char(string="Description", compute="_compute_name", store=True, readonly=False, required=True, precompute=True)
    quantity = fields.Float(default=1, digits=QTY_DIGITS, required=True)
    price_unit = fields.Float(string="Price", digits="Product Price", compute="_compute_price_unit", store=True, readonly=False, precompute=True)
    discount = fields.Float(string="Disc. %", digits="Discount")
    tax_ids = fields.Many2many("account.tax", "garage_job_line_tax_rel", "line_id", "tax_id", string="Taxes", compute="_compute_tax_ids",
                               store=True, readonly=False, precompute=True,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', 'parent_of', company_id)]")
    amount_untaxed = fields.Monetary(compute="_compute_amounts", store=True, string="Without Tax")
    amount_total = fields.Monetary(compute="_compute_amounts", store=True, string="Total")
    urgency = fields.Selection([("urgent", "Urgent"), ("soon", "Soon"), ("normal", "Asked for")], default="normal", required=True)

    decision = fields.Selection([("pending", "Waiting"), ("approved", "Approved"), ("declined", "Declined")], default="pending", required=True, copy=False)
    decided_by = fields.Char(readonly=True, copy=False)
    decided_on = fields.Datetime(readonly=True, copy=False)
    offered_from_id = fields.Many2one("garage.job.line", string="Offered Before", readonly=True, copy=False, ondelete="set null", index=True)
    offered_again_ids = fields.One2many("garage.job.line", "offered_from_id")

    technician_id = fields.Many2one("res.users", string="Technician", domain=[("share", "=", False)])
    hours = fields.Float(string="Hours Worked")
    fitted = fields.Boolean(string="Fitted", readonly=True, copy=False)
    move_ids = fields.One2many("stock.move", "garage_line_id", string="Stock Moves", groups=ADVISOR)
    available = fields.Float(compute="_compute_available", string="In Stock", digits=QTY_DIGITS)
    stocked = fields.Boolean(compute="_compute_available")
    invoice_line_ids = fields.One2many("account.move.line", "garage_line_id", groups=ADVISOR)
    can_price = fields.Boolean(compute="_compute_can_price")
    invoiced = fields.Boolean(compute="_compute_invoiced", store=True, compute_sudo=True)
    cost = fields.Monetary(compute="_compute_cost", store=True, compute_sudo=True, groups=MANAGER)
    margin = fields.Monetary(compute="_compute_cost", store=True, compute_sudo=True, groups=MANAGER)

    # ------------------------------------------------------------------ computed
    # One method for each field: a value that was given for one must not keep the others from being filled in.
    @api.depends("product_id")
    def _compute_kind(self):
        for line in self:
            line.kind = "part" if line.product_id and line.product_id.type != "service" else "labour"

    @api.depends("product_id")
    def _compute_name(self):
        for line in self:
            line.name = line.product_id.display_name if line.product_id else line.name or ""

    @api.depends("product_id")
    def _compute_price_unit(self):
        for line in self:
            if not line.product_id:
                line.price_unit = line.price_unit
                continue
            company = line.job_id.company_id or self.env.company
            product = line.product_id.with_company(company)
            line.price_unit = product.currency_id._convert(product.lst_price, company.currency_id, company, fields.Date.context_today(line), round=False)

    @api.depends("product_id", "job_id.partner_id")
    def _compute_tax_ids(self):
        for line in self:
            company = line.job_id.company_id
            own = company.sudo().parent_ids  # a branch uses the taxes of its parent; the company itself is included
            taxes = line.product_id.sudo().taxes_id.filtered(lambda tax: tax.company_id in own)
            position = self.env["account.fiscal.position"].sudo().with_company(company)._get_fiscal_position(line.job_id.partner_id)
            line.tax_ids = position.map_tax(taxes) if position else taxes

    @api.depends("quantity", "price_unit", "discount", "tax_ids", "job_id.partner_id")
    def _compute_amounts(self):
        for line in self:
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            currency = line.currency_id or line.company_id.currency_id or self.env.company.currency_id
            taxes = line.sudo().tax_ids
            if taxes:
                result = taxes.compute_all(price, currency=currency, quantity=line.quantity, product=line.product_id.sudo(), partner=line.job_id.partner_id.sudo())
                line.amount_untaxed, line.amount_total = result["total_excluded"], result["total_included"]
            else:
                line.amount_untaxed = line.amount_total = currency.round(price * line.quantity)

    @api.depends("product_id", "job_id.company_id")
    def _compute_available(self):
        for line in self:
            product = line.product_id
            line.stocked = bool(product) and is_stocked(product)
            line.available = product.sudo().with_company(line.company_id).with_context(
                location=line._stock_location().id).qty_available if line.stocked else 0.0

    @api.depends_context("uid")
    def _compute_can_price(self):
        self.can_price = self.env.user.has_group(ADVISOR)

    @api.depends("invoice_line_ids.parent_state", "invoice_line_ids.move_id.payment_state")
    def _compute_invoiced(self):
        """On an invoice that still counts: not cancelled, and not taken back in full by a credit note."""
        for line in self:
            line.invoiced = any(item.move_id.move_type == "out_invoice" and item.parent_state != "cancel" and item.move_id.payment_state != "reversed"
                                for item in line.invoice_line_ids)

    @api.depends("quantity", "product_id", "amount_untaxed", "kind")
    def _compute_cost(self):
        for line in self:
            line.cost = line.product_id.with_company(line.company_id).standard_price * line.quantity
            line.margin = line.amount_untaxed - line.cost

    @api.constrains("quantity", "discount", "price_unit", "hours")
    def _check_numbers(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(self.env._("The quantity of %s must be above zero.", line.name))
            if not 0 <= line.discount <= 100:
                raise ValidationError(self.env._("A discount is between 0 and 100 percent."))
            if line.price_unit < 0 or line.hours < 0:
                raise ValidationError(self.env._("Prices and hours can't be negative."))

    # ------------------------------------------------------------------ who may change what
    @api.model_create_multi
    def create(self, vals_list):
        advisor = self.env.su or self.env.user.has_group(ADVISOR)
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals, OWN_STEPS)
                if not advisor and PRICE_FIELDS & set(vals):
                    raise AccessError(self.env._("Only an advisor can set prices or record the customer's answer."))
            self = without_defaults(self, OWN_STEPS if advisor else OWN_STEPS | PRICE_FIELDS)
        lines = super().create(vals_list)
        for line in lines:
            if line.job_id.state in ("delivered", "cancelled"):
                raise UserError(self.env._("%s is closed. Items can't be added.", line.job_id.name))
            if line.decision != "pending":
                line._record_decision()
        return lines

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, OWN_STEPS | {"job_id"})
            if PRICE_FIELDS & set(vals) and not self.env.user.has_group(ADVISOR):
                raise AccessError(self.env._("Only an advisor can set prices or record the customer's answer."))
        changed = WHAT & set(vals)
        if changed or "decision" in vals:
            for line in self:
                if line.invoiced:
                    raise UserError(self.env._("%s is already invoiced and can't be changed.", line.name))
                if line.fitted and ({"product_id", "quantity", "kind"} & changed or vals.get("decision", "approved") != "approved"):
                    raise UserError(self.env._("Take %s out first: it is marked as fitted.", line.name))
        before = {line.id: (line.product_id, line.name, line.quantity, line.amount_total) for line in self if line.decision == "approved"} if changed else {}
        result = super().write(vals)
        if vals.get("hours"):  # work has a name on it
            for line in self.filtered(lambda line: not line.technician_id and line.job_id.technician_id):
                line.technician_id = line.job_id.technician_id
        if "decision" in vals and not self.env.su:
            self._record_decision()
        elif before:
            self.filtered(lambda line: line.id in before)._ask_again_if_more(before)
        return result

    def unlink(self):
        for line in self:
            if line.fitted or line.invoiced:
                raise UserError(self.env._("%s is fitted or invoiced and can't be deleted.", line.name))
        return super().unlink()

    def _record_decision(self):
        """An advisor wrote down what the customer said: keep the advisor's name."""
        for line in self:
            decided = line.decision != "pending"
            line.sudo().write({"decided_by": self.env.user.name if decided else False, "decided_on": fields.Datetime.now() if decided else False})

    def _decide(self, decision, who, when):
        if self:
            self.sudo().write({"decision": decision, "decided_by": who, "decided_on": when})

    def _ask_again_if_more(self, before):
        """An approval covers what was shown. Something else, or a higher amount, needs a new answer; a lower price does not."""
        for line in self:
            product, name, quantity, amount = before[line.id]
            more = line.currency_id.compare_amounts(line.amount_total, amount) > 0
            if line.product_id != product or line.name != name or line.quantity > quantity or more:
                line.sudo().write({"decision": "pending", "decided_by": False, "decided_on": False})
                line.job_id.message_post(body=self.env._("%s was changed after the customer approved it. It has to be approved again.", line.name),
                                         subtype_xmlid="mail.mt_note")

    # ------------------------------------------------------------------ stock
    def _stock_location(self):
        warehouse = self.env["stock.warehouse"].sudo().search([("company_id", "=", (self.company_id or self.env.company).id)], limit=1)
        return warehouse.lot_stock_id

    def _move(self, back=False):
        """One finished stock move from the workshop's stock to the customer, or back. The technician needs no stock role for it."""
        self.ensure_one()
        env = self.sudo().env
        stock = self._stock_location()
        customer = env.ref("stock.stock_location_customers")
        if not stock:
            raise UserError(self.env._("There is no warehouse for %s.", self.company_id.name))
        product = self.product_id.sudo()
        if product.tracking in ("lot", "serial"):
            raise UserError(self.env._("%s is tracked by lot or serial number. Hand it out with a delivery in Inventory.", product.display_name))
        source, target = (customer, stock) if back else (stock, customer)
        values = {"product_id": product.id, "product_uom_qty": self.quantity, move_uom_field(env): product.uom_id.id, "location_id": source.id,
                  "location_dest_id": target.id, "company_id": self.company_id.id, "origin": self.job_id.name, "garage_line_id": self.id}
        if "name" in env["stock.move"]._fields:
            values["name"] = "%s %s" % (self.job_id.name, self.name)
        move = env["stock.move"].with_company(self.company_id).create(values)
        move._action_confirm(merge=False)
        move._action_assign()
        move.quantity = self.quantity
        move.picked = True
        move._action_done()
        if move.state != "done":
            raise UserError(self.env._("The stock of %s could not be updated.", product.display_name))

    def action_fit(self):
        for line in self:
            line.job_id._check_state("work")
            if line.kind != "part" or line.fitted:
                raise UserError(self.env._("%s is not a part, or is already fitted.", line.name))
            if line.decision != "approved":
                raise UserError(self.env._("The customer has not approved %s.", line.name))
            if line.product_id and is_stocked(line.product_id):
                line._move()
            line.sudo().write({"fitted": True, **({} if line.technician_id else {"technician_id": self.env.uid})})
        return True

    def action_take_out(self):
        for line in self:
            line.job_id._check_state("work")
            if not line.fitted:
                raise UserError(self.env._("%s is not fitted.", line.name))
            if line.invoiced:
                raise UserError(self.env._("%s is already invoiced and can't be changed.", line.name))
            if line.product_id and is_stocked(line.product_id):
                line._move(back=True)
            line.sudo().fitted = False
        return True

    # ------------------------------------------------------------------ declined earlier
    def action_offer_again(self):
        """Put an item the customer declined at an earlier visit on today's estimate, at today's price."""
        self.ensure_one()
        job = self.env["garage.job"].browse(self.env.context.get("garage_job_id")).exists()
        if not job or job.vehicle_id != self.vehicle_id or job == self.job_id:
            raise UserError(self.env._("Open the job card of this vehicle and offer it from there."))
        if self.decision != "declined" or self.offered_again_ids:
            raise UserError(self.env._("%s was already offered again.", self.name))
        again = self.create({"job_id": job.id, "product_id": self.product_id.id, "name": self.name, "quantity": self.quantity,
                             "urgency": self.urgency, **({} if self.product_id else self._own_price())})
        again.sudo().offered_from_id = self
        return True

    def _own_price(self):
        return {"price_unit": self.price_unit, "tax_ids": [(6, 0, self.tax_ids.ids)]} if self.env.su or self.env.user.has_group(ADVISOR) else {}

    # ------------------------------------------------------------------ invoice
    def _invoice_values(self):
        self.ensure_one()
        return {"product_id": self.product_id.id, "name": self.name, "quantity": self.quantity, "price_unit": self.price_unit,
                "discount": self.discount, "tax_ids": [(6, 0, self.tax_ids.ids)], "garage_line_id": self.id}


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    garage_line_id = fields.Many2one("garage.job.line", readonly=True, copy=True, index=True, ondelete="restrict")


class StockMove(models.Model):
    _inherit = "stock.move"

    garage_line_id = fields.Many2one("garage.job.line", string="Garage Item", readonly=True, copy=False, index=True, ondelete="restrict")
