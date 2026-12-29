# -*- coding: utf-8 -*-
"""New Job Card: one screen from the number plate to the job."""
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.garage_vehicle import plate_key


class GarageIntake(models.TransientModel):
    _name = "garage.intake"
    _description = "New job card"

    plate = fields.Char(string="Number Plate", required=True)
    vehicle_id = fields.Many2one("garage.vehicle", compute="_compute_vehicle_id", string="Known Vehicle")
    open_job_id = fields.Many2one("garage.job", compute="_compute_vehicle_id", string="Open Job")
    declined_count = fields.Integer(compute="_compute_vehicle_id")
    partner_id = fields.Many2one("res.partner", string="Customer", compute="_compute_partner_id", store=True, readonly=False)
    make_id = fields.Many2one("garage.make", string="Make")
    model_id = fields.Many2one("garage.model", string="Model", domain="[('make_id', '=', make_id)]")
    odometer = fields.Integer()
    fuel_level = fields.Selection([("0", "Empty"), ("1", "1/4"), ("2", "1/2"), ("3", "3/4"), ("4", "Full")], string="Fuel")
    request = fields.Text(string="What the Customer Says", required=True)
    belongings = fields.Char(string="Left in the Vehicle")
    promised_on = fields.Datetime(string="Promised for")
    technician_id = fields.Many2one("res.users", string="Technician", domain=[("share", "=", False)])

    @api.model
    def _open(self, plate=False):
        return {"type": "ir.actions.act_window", "name": self.env._("New Job Card"), "res_model": "garage.intake", "view_mode": "form",
                "views": [(False, "form")], "target": "new", "context": {"default_plate": plate or False}}

    @api.depends("plate")
    def _compute_vehicle_id(self):
        for intake in self:
            vehicle = self.env["garage.vehicle"]._find_plate(intake.plate)
            intake.vehicle_id = vehicle
            intake.open_job_id = vehicle.job_ids.filtered(lambda job: job.state not in ("delivered", "cancelled"))[:1]
            intake.declined_count = len(vehicle.declined_line_ids)

    @api.depends("vehicle_id")
    def _compute_partner_id(self):
        for intake in self:
            intake.partner_id = intake.vehicle_id.partner_id or intake.partner_id

    def action_create(self):
        self.ensure_one()
        if not plate_key(self.plate):
            raise UserError(self.env._("A number plate needs letters or digits."))
        if not self.partner_id:
            raise UserError(self.env._("Choose or create the customer."))
        vehicle = self.vehicle_id
        if not vehicle:
            vehicle = self.env["garage.vehicle"].create({"plate": self.plate.strip().upper(), "partner_id": self.partner_id.id,
                                                         "make_id": self.make_id.id, "model_id": self.model_id.id})
        elif not vehicle.active:
            vehicle.active = True
        job = self.env["garage.job"].create({
            "vehicle_id": vehicle.id, "partner_id": self.partner_id.id, "odometer": self.odometer, "fuel_level": self.fuel_level,
            "request": self.request, "belongings": self.belongings, "promised_on": self.promised_on, "technician_id": self.technician_id.id})
        return {"type": "ir.actions.act_window", "res_model": "garage.job", "res_id": job.id, "view_mode": "form", "views": [(False, "form")], "target": "current"}
