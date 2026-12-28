# -*- coding: utf-8 -*-
import hashlib
import json
import secrets

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .compat import check_access, refuse_values, use_new_icons, without_defaults

ADVISOR = "scidecs_garage.group_garage_advisor"
OPEN = ("received", "estimate", "work", "ready")
# Set by the buttons only, and set by an advisor only
OWN_STEPS = {"name", "state", "access_token", "sent_on", "answered_on", "delivered_on", "invoice_ids", "declined_line_ids"}
ADVISOR_FIELDS = {"vehicle_id", "partner_id", "company_id", "advisor_id", "received_on", "next_service_date", "next_service_odometer"}


class GarageJob(models.Model):
    _name = "garage.job"
    _description = "Job card"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "priority desc, promised_on, id desc"
    _rec_names_search = ["name", "plate", "partner_id.name"]

    name = fields.Char(string="Job", required=True, readonly=True, copy=False, default="/")
    state = fields.Selection([
        ("received", "Received"), ("estimate", "Waiting for Customer"), ("work", "In Progress"), ("ready", "Ready"),
        ("delivered", "Delivered"), ("cancelled", "Cancelled"),
    ], string="Status", default="received", required=True, readonly=True, copy=False, tracking=True, index=True, group_expand="_expand_states")
    priority = fields.Selection([("0", "Normal"), ("1", "Urgent")], default="0")
    company_id = fields.Many2one("res.company", required=True, readonly=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    vehicle_id = fields.Many2one("garage.vehicle", required=True, index=True, ondelete="restrict", domain="[('company_id', '=', company_id)]")
    plate = fields.Char(related="vehicle_id.plate", store=True, string="Number Plate")
    vehicle_name = fields.Char(related="vehicle_id.kind_name", string="Make and Model")
    make_id = fields.Many2one(related="vehicle_id.make_id", store=True)
    partner_id = fields.Many2one("res.partner", string="Customer", required=True, index=True, tracking=True,
                                 compute="_compute_partner_id", store=True, readonly=False, precompute=True)
    phone = fields.Char(related="partner_id.phone")
    advisor_id = fields.Many2one("res.users", string="Advisor", default=lambda self: self.env.user, domain=[("share", "=", False)], tracking=True)
    technician_id = fields.Many2one("res.users", string="Technician", domain=[("share", "=", False)], tracking=True, index=True)
    received_on = fields.Datetime(default=fields.Datetime.now, required=True)
    promised_on = fields.Datetime(string="Promised for", tracking=True)
    late = fields.Boolean(compute="_compute_late")
    can_change = fields.Boolean(compute="_compute_can_change")
    odometer = fields.Integer(help="Reading when the vehicle came in.")
    odometer_unit = fields.Selection(related="vehicle_id.odometer_unit")
    fuel_level = fields.Selection([("0", "Empty"), ("1", "1/4"), ("2", "1/2"), ("3", "3/4"), ("4", "Full")], string="Fuel")
    request = fields.Text(string="What the Customer Says", required=True)
    belongings = fields.Char(string="Left in the Vehicle")
    photo_ids = fields.Many2many("ir.attachment", "garage_job_photo_rel", "job_id", "attachment_id", string="Photos")
    internal_note = fields.Text(help="Never shown to the customer.")

    line_ids = fields.One2many("garage.job.line", "job_id", string="Estimate", copy=False)
    work_line_ids = fields.One2many("garage.job.line", "job_id", string="Work", domain=[("decision", "!=", "declined")], copy=False)
    inspection_ids = fields.One2many("garage.inspection.line", "job_id", string="Inspection", copy=False)
    checklist_id = fields.Many2one("garage.checklist", string="Checklist")
    package_id = fields.Many2one("garage.package", string="Service Package", domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    declined_line_ids = fields.One2many("garage.job.line", compute="_compute_declined_line_ids", string="Declined Earlier")
    pending_count = fields.Integer(compute="_compute_amounts", store=True, string="Items Waiting")
    amount_untaxed = fields.Monetary(compute="_compute_amounts", store=True, string="Without Tax")
    amount_tax = fields.Monetary(compute="_compute_amounts", store=True, string="Tax")
    amount_total = fields.Monetary(compute="_compute_amounts", store=True, string="Total", help="Without declined items.")
    amount_approved = fields.Monetary(compute="_compute_amounts", store=True, string="Approved")

    access_token = fields.Char(copy=False, readonly=True, groups=ADVISOR)
    estimate_url = fields.Char(compute="_compute_estimate_url", string="Link for the Customer", groups=ADVISOR)
    sent_on = fields.Datetime(string="Estimate Sent", readonly=True, copy=False)
    answered_on = fields.Datetime(string="Customer Answered", readonly=True, copy=False)
    invoice_ids = fields.One2many("account.move", "garage_job_id", string="Invoices", groups=ADVISOR)
    invoice_count = fields.Integer(compute="_compute_invoice_count", groups=ADVISOR)
    to_invoice = fields.Boolean(compute="_compute_to_invoice", groups=ADVISOR)
    delivered_on = fields.Datetime(readonly=True, copy=False)
    next_service_date = fields.Date(string="Next Service", help="Goes to the vehicle on delivery. The advisor is reminded two weeks before.")
    next_service_odometer = fields.Integer(string="Next Service at")

    # ------------------------------------------------------------------ computed
    @api.model
    def _expand_states(self, states, domain, *_order):
        return list(OPEN)

    @api.depends("vehicle_id")
    def _compute_partner_id(self):
        for job in self:
            if job.vehicle_id and (not job.partner_id or job._origin.vehicle_id != job.vehicle_id):
                job.partner_id = job.vehicle_id.partner_id

    @api.depends_context("uid")
    def _compute_can_change(self):
        self.can_change = self.env.user.has_group(ADVISOR)

    @api.depends("promised_on", "state")
    def _compute_late(self):
        now = fields.Datetime.now()
        for job in self:
            job.late = bool(job.promised_on and job.promised_on < now and job.state in ("received", "estimate", "work"))

    @api.depends("line_ids.decision", "line_ids.amount_untaxed", "line_ids.amount_total")
    def _compute_amounts(self):
        for job in self:
            offered = job.line_ids.filtered(lambda line: line.decision != "declined")
            job.amount_untaxed = sum(offered.mapped("amount_untaxed"))
            job.amount_total = sum(offered.mapped("amount_total"))
            job.amount_tax = job.amount_total - job.amount_untaxed
            job.amount_approved = sum(offered.filtered(lambda line: line.decision == "approved").mapped("amount_total"))
            job.pending_count = len(offered.filtered(lambda line: line.decision == "pending"))

    @api.depends("vehicle_id")
    def _compute_declined_line_ids(self):
        for job in self:
            job.declined_line_ids = job.vehicle_id.declined_line_ids.filtered(lambda line: line.job_id != job._origin)

    @api.depends("access_token")
    def _compute_estimate_url(self):
        for job in self:
            job.estimate_url = "%s/garage/estimate/%s" % (job.get_base_url(), job.access_token) if job.access_token else False

    def _compute_invoice_count(self):
        for job in self:
            job.invoice_count = len(job.invoice_ids)

    @api.depends("line_ids.decision", "line_ids.invoiced", "state")
    def _compute_to_invoice(self):
        for job in self:
            job.to_invoice = job.state in ("work", "ready", "delivered") and bool(job._lines_to_invoice())

    @api.constrains("odometer", "vehicle_id", "company_id")
    def _check_job(self):
        for job in self:
            if job.odometer < 0:
                raise ValidationError(self.env._("The odometer can't be negative."))
            if job.vehicle_id.company_id != job.company_id:
                raise ValidationError(self.env._("The vehicle belongs to another company."))

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        use_new_icons(arch)
        return arch, view

    # ------------------------------------------------------------------ records
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals, OWN_STEPS)
            self = without_defaults(self, OWN_STEPS)
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                company = vals.get("company_id") or self.env.company.id
                vals["name"] = self.env["ir.sequence"].with_company(company).sudo().next_by_code("garage.job") or "/"
        jobs = super().create(vals_list)
        for job in jobs:
            job._keep_odometer()
        return jobs

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, OWN_STEPS)
            if ADVISOR_FIELDS & set(vals):
                self._check_advisor()
        if {"vehicle_id", "partner_id", "company_id"} & set(vals):
            for job in self:
                if job.state in ("delivered", "cancelled") or job.line_ids.filtered(lambda line: line.invoiced or line.fitted):
                    raise UserError(self.env._("The vehicle and the customer can't be changed after fitting, invoicing or delivery."))
        customers = {job.id: job.partner_id for job in self}
        result = super().write(vals)
        for job in self:
            approved = job.line_ids.filtered(lambda line: line.decision == "approved")
            if approved and job.partner_id != customers[job.id]:  # somebody else pays now
                approved.sudo().write({"decision": "pending", "decided_by": False, "decided_on": False})
                job.message_post(body=self.env._("The customer was changed. The approved items have to be approved again."), subtype_xmlid="mail.mt_note")
            if job.state == "delivered" and {"next_service_date", "next_service_odometer"} & set(vals):
                job._next_service_to_vehicle()
        if "odometer" in vals:
            for job in self:
                job._keep_odometer()
        return result

    def unlink(self):
        if any(job.sudo().invoice_ids or job.line_ids.filtered("fitted") for job in self):
            raise UserError(self.env._("A job with an invoice or fitted parts can't be deleted. Cancel it instead."))
        return super().unlink()

    def _keep_odometer(self):
        """The vehicle remembers the highest reading."""
        vehicle = self.vehicle_id.sudo()
        if self.odometer > vehicle.odometer:
            vehicle.odometer = self.odometer

    def _set_state(self, state, **vals):
        """Statuses change only here, after the check of the button that was pressed."""
        check_access(self, "write")
        self.sudo().write(dict(vals, state=state))

    def _check_advisor(self):
        if not self.env.su and not self.env.user.has_group(ADVISOR):
            raise AccessError(self.env._("Only an advisor can do this."))

    def _check_state(self, *states):
        for job in self:
            if job.state not in states:
                raise UserError(self.env._("%(job)s is %(state)s: this step is not possible now.", job=job.name,
                                           state=dict(self._fields["state"]._description_selection(self.env))[job.state]))

    # ------------------------------------------------------------------ inspection and estimate
    def action_start_inspection(self):
        self.ensure_one()
        self._check_state("received", "estimate", "work")
        if not self.checklist_id:
            raise UserError(self.env._("Choose a checklist first."))
        known = set(self.inspection_ids.mapped("name"))
        self.write({"inspection_ids": [(0, 0, {"name": point.name, "area": point.area, "sequence": index, "product_id": point.product_id.id})
                                       for index, point in enumerate(self.checklist_id.point_ids, len(self.inspection_ids)) if point.name not in known]})
        return True

    def action_all_good(self):
        """The rest of the list is fine: only the findings are typed."""
        self.inspection_ids.filtered(lambda line: not line.result).write({"result": "good"})
        return True

    def action_add_package(self):
        self.ensure_one()
        self._check_state("received", "estimate", "work")
        if not self.package_id:
            raise UserError(self.env._("Choose a service package first."))
        self.env["garage.job.line"].create([{"job_id": self.id, "product_id": item.product_id.id, "quantity": item.quantity}
                                            for item in self.package_id.line_ids])
        self.package_id = False
        return True

    def action_send_estimate(self):
        """Make the link and show it, with the choice to email it."""
        self.ensure_one()
        self._check_advisor()
        self._check_state("received", "estimate", "work", "ready")
        if not self.pending_count:
            raise UserError(self.env._("There is no item that waits for an answer."))
        if not self.sudo().access_token:
            self.sudo().access_token = secrets.token_urlsafe(24)
        return {"type": "ir.actions.act_window", "name": self.env._("Send Estimate"), "res_model": "garage.send", "view_mode": "form",
                "views": [(False, "form")], "target": "new", "context": {"default_job_id": self.id}}

    def action_new_link(self):
        """The old link stops working at once."""
        self._check_advisor()
        for job in self:
            job.sudo().access_token = secrets.token_urlsafe(24)
        return True

    def _estimate_sent(self):
        self.ensure_one()
        self._set_state("estimate" if self.state == "received" else self.state, sent_on=fields.Datetime.now())

    def _pending_key(self):
        """Changes when anything the customer is asked about changes."""
        self.ensure_one()
        shown = [[line.id, line.product_id.id, line.name, line.quantity, line.urgency, line.currency_id.round(line.amount_total)]
                 for line in self.line_ids.filtered(lambda line: line.decision == "pending").sorted("id")]
        return hashlib.sha256(json.dumps(shown).encode()).hexdigest()

    def _answered(self, approved, who):
        """The answers of the customer, from the page behind the link. ``approved`` are ids of approved lines."""
        self.ensure_one()
        job = self.sudo()
        pending = job.line_ids.filtered(lambda line: line.decision == "pending")
        yes = pending.filtered(lambda line: line.id in approved)
        now = fields.Datetime.now()
        yes._decide("approved", who, now)
        (pending - yes)._decide("declined", who, now)
        job.answered_on = now
        job.message_post(body=self.env._("%(name)s answered on the estimate page. Approved: %(yes)s. Declined: %(no)s.", name=who,
                                         yes=", ".join(yes.mapped("name")) or "-", no=", ".join((pending - yes).mapped("name")) or "-"),
                         subtype_xmlid="mail.mt_note")
        if job.advisor_id.active:
            job.activity_schedule("mail.mail_activity_data_todo", user_id=job.advisor_id.id,
                                  summary=self.env._("The customer answered the estimate"))

    def action_approve_all(self):
        """The customer said yes at the counter or on the phone."""
        self._check_advisor()
        for job in self:
            job._check_state("received", "estimate", "work", "ready")
            pending = job.line_ids.filtered(lambda line: line.decision == "pending")
            if not pending:
                raise UserError(self.env._("There is no item that waits for an answer."))
            pending.write({"decision": "approved"})
            job.message_post(body=self.env._("%s noted that the customer approved the open items.", self.env.user.name), subtype_xmlid="mail.mt_note")
        return True

    # ------------------------------------------------------------------ work
    def action_start(self):
        for job in self:
            job._check_state("received", "estimate")
            if not job.line_ids.filtered(lambda line: line.decision == "approved"):
                raise UserError(self.env._("The customer has not approved anything yet."))
            job._set_state("work", **({} if job.technician_id else {"technician_id": self.env.uid}))
            job.line_ids.filtered(lambda line: line.decision == "approved" and not line.technician_id).technician_id = job.technician_id
        return True

    def action_ready(self):
        for job in self:
            job._check_state("work")
            if job.pending_count:
                raise UserError(self.env._("%s items still wait for the customer's answer.", job.pending_count))
            job._check_fitted()
            job._set_state("ready")
            if job.advisor_id.active and job.advisor_id != self.env.user:
                job.sudo().activity_schedule("mail.mail_activity_data_call", user_id=job.advisor_id.id,
                                             summary=self.env._("Ready: tell the customer"))
        return True

    def _check_fitted(self):
        missing = self.line_ids.filtered(lambda line: line.decision == "approved" and line.kind == "part" and not line.fitted)
        if missing:
            raise UserError(self.env._("These parts are not marked as fitted: %s.", ", ".join(missing.mapped("name"))))

    def action_back_to_work(self):
        for job in self:
            job._check_state("ready")
            job._set_state("work")
        return True

    # ------------------------------------------------------------------ invoice and delivery
    def _lines_to_invoice(self):
        return self.line_ids.filtered(lambda line: line.decision == "approved" and not line.invoiced)

    def action_invoice(self):
        self.ensure_one()
        self._check_advisor()
        self._check_state("work", "ready", "delivered")
        lines = self._lines_to_invoice()
        if not lines:
            raise UserError(self.env._("Every approved item is already invoiced."))
        position = self.env["account.fiscal.position"].with_company(self.company_id)._get_fiscal_position(self.partner_id)
        invoice = self.env["account.move"].with_company(self.company_id).create({
            "move_type": "out_invoice", "partner_id": self.partner_id.id, "garage_job_id": self.id, "currency_id": self.currency_id.id,
            "invoice_origin": self.name, "ref": self.plate, "fiscal_position_id": position.id if position else False,
            "invoice_line_ids": [(0, 0, line._invoice_values()) for line in lines]})
        return self._open_invoices(invoice)

    def _open_invoices(self, invoices):
        action = {"type": "ir.actions.act_window", "name": self.env._("Invoices"), "res_model": "account.move", "target": "current"}
        if len(invoices) == 1:
            return dict(action, res_id=invoices.id, view_mode="form", views=[(False, "form")])
        return dict(action, view_mode="list,form", views=[(False, "list"), (False, "form")], domain=[("id", "in", invoices.ids)])

    def action_open_invoices(self):
        self.ensure_one()
        return self._open_invoices(self.invoice_ids)

    def action_deliver(self):
        self._check_advisor()
        for job in self:
            job._check_state("ready")
            if job.pending_count:
                raise UserError(self.env._("%s items still wait for the customer's answer.", job.pending_count))
            job._check_fitted()
            if job._lines_to_invoice():
                raise UserError(self.env._("Make the invoice first: approved items of %s are not invoiced.", job.name))
            job._set_state("delivered", delivered_on=fields.Datetime.now())
            job._next_service_to_vehicle()
        return True

    def _next_service_to_vehicle(self):
        values = {name: self[name] for name in ("next_service_date", "next_service_odometer") if self[name]}
        if values:
            self.vehicle_id.sudo().write(values)

    def action_cancel(self):
        self._check_advisor()
        for job in self:
            job._check_state(*OPEN)
            if job.line_ids.filtered("fitted"):
                raise UserError(self.env._("Take the fitted parts out first: %s.", ", ".join(job.line_ids.filtered("fitted").mapped("name"))))
            if job.line_ids.filtered("invoiced"):
                raise UserError(self.env._("Cancel the invoice of %s first.", job.name))
            job._set_state("cancelled", access_token=False)
        return True

    def action_reopen(self):
        self._check_advisor()
        for job in self:
            job._check_state("cancelled")
            job._set_state("received")
        return True


class AccountMove(models.Model):
    _inherit = "account.move"

    # Copied, so that a credit note and a corrected invoice stay with the job
    garage_job_id = fields.Many2one("garage.job", string="Job Card", readonly=True, copy=True, index=True, ondelete="restrict")
