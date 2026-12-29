# -*- coding: utf-8 -*-
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .compat import sql_constraints, use_new_icons

REMIND_DAYS = 14


def plate_key(plate):
    """``mh 12-ab 1234`` and ``MH12AB1234`` are the same vehicle."""
    return re.sub(r"[\W_]", "", plate or "").upper()


class GarageMake(models.Model):
    _name = "garage.make"
    _description = "Vehicle make"
    _order = "name"

    name = fields.Char(required=True)
    model_ids = fields.One2many("garage.model", "make_id", string="Models")

    sql_constraints(locals(), ("name_uniq", "UNIQUE(name)", "This make is already in the list."))


class GarageModel(models.Model):
    _name = "garage.model"
    _description = "Vehicle model"
    _order = "make_id, name"

    name = fields.Char(required=True)
    make_id = fields.Many2one("garage.make", required=True, ondelete="cascade", index=True)

    sql_constraints(locals(), ("name_uniq", "UNIQUE(make_id, name)", "This model is already in the list."))


class GarageVehicle(models.Model):
    _name = "garage.vehicle"
    _description = "Vehicle"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "plate"
    _rec_names_search = ["plate", "plate_key", "vin", "partner_id.name"]

    plate = fields.Char(string="Number Plate", required=True, tracking=True)
    plate_key = fields.Char(compute="_compute_plate_key", store=True, index=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    active = fields.Boolean(default=True)
    partner_id = fields.Many2one("res.partner", string="Owner", required=True, tracking=True, index=True,
                                 domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    phone = fields.Char(related="partner_id.phone", string="Phone")
    make_id = fields.Many2one("garage.make", string="Make")
    model_id = fields.Many2one("garage.model", string="Model", domain="[('make_id', '=', make_id)]")
    kind_name = fields.Char(compute="_compute_kind_name", string="Make and Model")
    year = fields.Char(size=4)
    vin = fields.Char(string="VIN", help="Chassis number")
    color = fields.Char(string="Colour")
    fuel = fields.Selection([("petrol", "Petrol"), ("diesel", "Diesel"), ("hybrid", "Hybrid"), ("electric", "Electric"),
                             ("gas", "CNG or LPG"), ("other", "Other")])
    odometer = fields.Integer(help="The highest reading so far.")
    odometer_unit = fields.Selection([("km", "km"), ("mi", "miles")], string="Unit", default="km", required=True)
    image_128 = fields.Image(string="Picture", max_width=256, max_height=256)
    note = fields.Text(string="Notes")
    next_service_date = fields.Date(string="Next Service", tracking=True)
    next_service_odometer = fields.Integer(string="Next Service at")
    reminded_on = fields.Date(string="Reminder Made on", readonly=True, copy=False)
    job_ids = fields.One2many("garage.job", "vehicle_id", string="Jobs")
    job_count = fields.Integer(compute="_compute_job_count")
    declined_line_ids = fields.One2many("garage.job.line", compute="_compute_declined_line_ids", string="Declined Earlier")

    sql_constraints(locals(), ("plate_uniq", "UNIQUE(plate_key, company_id)", "There is already a vehicle with this number plate."))

    @api.depends("plate")
    def _compute_plate_key(self):
        for vehicle in self:
            vehicle.plate_key = plate_key(vehicle.plate)

    @api.depends("make_id", "model_id")
    def _compute_kind_name(self):
        for vehicle in self:
            vehicle.kind_name = " ".join(name for name in (vehicle.make_id.name, vehicle.model_id.name) if name)

    @api.depends("plate", "make_id", "model_id")
    def _compute_display_name(self):
        for vehicle in self:
            vehicle.display_name = "%s (%s)" % (vehicle.plate or "", vehicle.kind_name) if vehicle.kind_name else vehicle.plate or ""

    @api.depends("job_ids")
    def _compute_job_count(self):
        for vehicle in self:
            vehicle.job_count = len(vehicle.job_ids)

    @api.depends("job_ids.line_ids.decision", "job_ids.line_ids.offered_again_ids")
    def _compute_declined_line_ids(self):
        for vehicle in self:
            vehicle.declined_line_ids = vehicle.job_ids.line_ids.filtered(lambda line: line.decision == "declined" and not line.offered_again_ids)

    @api.constrains("plate", "year", "odometer", "model_id", "make_id")
    def _check_vehicle(self):
        for vehicle in self:
            if not plate_key(vehicle.plate):
                raise ValidationError(self.env._("A number plate needs letters or digits."))
            if vehicle.year and not (vehicle.year.isdigit() and 1900 <= int(vehicle.year) <= fields.Date.today().year + 1):
                raise ValidationError(self.env._("Check the year of %s.", vehicle.plate))
            if vehicle.odometer < 0:
                raise ValidationError(self.env._("The odometer can't be negative."))
            if vehicle.model_id and vehicle.model_id.make_id != vehicle.make_id:
                raise ValidationError(self.env._("%(model)s is not a model of %(make)s.", model=vehicle.model_id.name, make=vehicle.make_id.name or "-"))

    @api.onchange("make_id")
    def _onchange_make_id(self):
        if self.model_id.make_id != self.make_id:
            self.model_id = False

    def write(self, vals):
        if "next_service_date" in vals:
            vals = dict(vals, reminded_on=False)
        return super().write(vals)

    @api.model
    def _find_plate(self, plate, company=None):
        key = plate_key(plate)
        return self.with_context(active_test=False).search(
            [("plate_key", "=", key), ("company_id", "=", (company or self.env.company).id)], limit=1) if key else self.browse()

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        use_new_icons(arch)
        return arch, view

    def action_jobs(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("scidecs_garage.action_garage_job")
        action.update({"domain": [("vehicle_id", "=", self.id)], "context": {"default_vehicle_id": self.id}, "view_mode": "list,form",
                       "views": [(False, "list"), (False, "form")]})
        return action

    def action_new_job(self):
        self.ensure_one()
        return self.env["garage.intake"]._open(self.plate)

    @api.model
    def _a_manager(self, company):
        """Somebody to remind when every advisor of the vehicle has left."""
        users = self.env["res.users"].search([("share", "=", False), ("company_ids", "in", company.ids)], order="id")
        return users.filtered(lambda user: user.has_group("scidecs_garage.group_garage_manager"))[:1]

    @api.model
    def _cron_remind(self):
        """Two weeks before a service is due, the advisor of the last visit gets a to-do to call the customer."""
        today = fields.Date.context_today(self)
        for vehicle in self.search([("next_service_date", "!=", False), ("next_service_date", "<=", today + timedelta(days=REMIND_DAYS)),
                                    ("reminded_on", "=", False)]):
            advisor = vehicle.job_ids.sorted("id", reverse=True).advisor_id.filtered("active")[:1] or self._a_manager(vehicle.company_id)
            if not advisor:
                continue
            vehicle.activity_schedule("mail.mail_activity_data_call", date_deadline=max(today, vehicle.next_service_date - timedelta(days=REMIND_DAYS)),
                                      user_id=advisor.id, summary=self.env._("Service due: %s", vehicle.plate),
                                      note=self.env._("Next service of %(plate)s is due on %(date)s. Owner: %(owner)s", plate=vehicle.display_name,
                                                      date=vehicle.next_service_date, owner=vehicle.partner_id.display_name))
            vehicle.reminded_on = today
