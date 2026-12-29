# Garage & Vehicle Repair

Job cards for car, van and two-wheeler workshops: inspection, an estimate the customer approves item by item on the phone,
parts from stock, invoice and the next service. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise.
Published by [Scidecs](https://www.scidecs.com).

## Install

Copy `scidecs_garage` into your addons folder, restart Odoo, update the apps list and install **Garage & Vehicle Repair**.
The user *Administrator* becomes *Garage: Manager*. Give the roles to others in their user form.

## One visit

1. **Garage > New Job Card.** Type the number plate, in any spelling. A known vehicle brings its owner and history, and
   tells you what was declined at an earlier visit.
2. **Inspection.** Choose a checklist, note what is not good and press *Add to Estimate*. *The Rest Is Good* fills in the others.
3. **Estimate.** Add parts, labour or a service package. *Send Estimate* makes a link: email it, or copy it into WhatsApp or SMS.
4. **The customer** opens the link without a login and answers *Yes, do it* or *Not now* for every item. The advisor gets a
   to-do. *Customer Said Yes* is for an answer at the counter or by phone.
5. **Work.** The technician enters hours and presses *Fitted* for each part. That takes the part out of stock.
6. **Invoice and deliver.** The invoice holds the approved items. The next service date goes to the vehicle, and the advisor
   is reminded two weeks before.

## Who can do what

| | Technician | Advisor | Manager |
|---|---|---|---|
| See job cards and vehicles | yes | yes | yes |
| Inspection, hours, fitted parts, add an item | yes | yes | yes |
| Set prices, discounts and taxes, record an answer | no | yes | yes |
| New job card, send estimate, invoice, deliver, cancel | no | yes | yes |
| Cost and margin, service packages, checklists | no | no | yes |

The advisor role includes Odoo's Invoicing rights.

## Rules the app keeps

- Only approved items can be fitted or invoiced, and a job is delivered only when nothing is open. If an approved item is changed to something else or gets more expensive,
  it has to be approved again. A lower price does not.
- The link shows the estimate and findings marked soon or urgent, with their photos. It shows no cost, stock, phone number or
  internal note. It works until the vehicle is delivered, and *New Link* stops the old one at once.
- If the estimate changes while the customer is reading, the answer is not taken and the new estimate is shown.
- A fitted part leaves the stock once. *Take Out* brings it back.
- After a full credit note the items can be invoiced again.

## Limits to know about

- Whoever has the link can answer. The name is typed by the customer and is not a signature.
- The email needs a mail server in Odoo. The link needs an address that customers can reach.
- Parts with lot or serial numbers can't be fitted here. Hand them out with a delivery in Inventory.
- Parts come from the first warehouse of the company. A part that is not in stock can still be fitted; the stock then goes below zero.
- Technicians see no cost on a job. The cost field on the product page itself is visible to every employee in Odoo.
- Taxes are worked out per item, as on the estimate. An invoice with taxes rounded in total can differ by a cent.
- No online booking, insurance claims, number plate look-up or parts catalogue.

## Development

`scripts/make_series.py <17|18|19|20> <dest>` writes the module for one Odoo version. The tests answer estimates with real
web requests.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and
set-up help. *Skip* sends no contact details and is not asked again.

The app checks once a day for updates and critical fixes and shows them in *Garage > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts,
record counts for this app and an alert contact if you entered one. Never number plates, customers, vehicles, prices or the content of a job.
Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
