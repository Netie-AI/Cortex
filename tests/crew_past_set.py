"""How well "have I made this before" finds the right document, and how often it says yes when it should not.

    python -m tests.crew_past_set            both sets of questions, with every miss
    python -m tests.crew_past_set --tune     only the first set

Everything is invented. The documents share many words on purpose: several proposals, several quotations, several letters
to suppliers. The rule was made on ``TUNE``. Its first run on ``FIRST`` and ``FIRST_NEVER`` found the right one in the first three
for 40 of 40 and never said a wrong yes in 20, but it stayed silent on 10 of the 40. So one part of the rule was changed, and
``ASKED`` and ``NEVER``, written before that change and not looked at until it was done, are the ones that are reported.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

#: (id, folder and name, text)
DOCS: list[tuple[str, str, str]] = [
    ("cold-proposal", "Proposals/Cold storage for Bayview Hospital.md", "# Proposal: cold storage for Bayview Hospital\nWe offer a vaccine fridge room with two alarms, a generator and a log of the temperature every ten minutes. Price RM 84,000 with one year of service."),
    ("office-proposal", "Proposals/Office move for Hillside Law.md", "# Proposal: moving the office of Hillside Law\nForty desks, 300 boxes of files and the server cabinet go over one weekend. We label each box and set the desks up before Monday."),
    ("solar-proposal", "Proposals/Solar panels for Riverbank Mill.md", "# Proposal: solar panels on the roof of Riverbank Mill\n210 panels, 95 kWp, back in about five years. The roof must be checked for load before we begin."),
    ("cctv-proposal", "Proposals/Cameras for Lakeside School.md", "# Proposal: security cameras for Lakeside School\nSixteen cameras at the gates and the car park, pictures kept for 30 days. No camera looks into a classroom."),
    ("web-proposal", "Proposals/New website for Eastfield Bakery.md", "# Proposal: a new website for Eastfield Bakery\nFive pages, an order form for cakes and photos of the shop. The owner can change the menu herself."),
    ("catering-proposal", "Proposals/Canteen for Westpoint Factory.md", "# Proposal: running the canteen at Westpoint Factory\nBreakfast and lunch for 450 workers, halal kitchen, a menu that repeats every three weeks."),
    ("chair-quote", "Quotations/Chairs for Selat College.md", "# Quotation\nSelat College\n120 stacking chairs, blue, RM 145 each. Delivery to the hall in two weeks. Valid 30 days."),
    ("aircon-quote", "Quotations/Air conditioner service Northgate Clinic.md", "# Quotation\nNorthgate Clinic\nCleaning and gas for nine air conditioners, four visits a year, RM 3,960."),
    ("print-quote", "Quotations/Brochure printing for Selat Travel.md", "# Quotation\nSelat Travel\n5,000 brochures, A5, matt paper, folded, RM 2,250. Artwork from you."),
    ("floor-quote", "Quotations/Epoxy floor for Riverbank Mill.md", "# Quotation\nRiverbank Mill\nGrey epoxy floor for 640 square metres, two coats, RM 28 per square metre. The hall must be empty for four days."),
    ("bus-quote", "Quotations/Bus for the staff trip.md", "# Quotation\nTwo buses with 44 seats to the beach and back, RM 2,800, driver and toll included."),
    ("lift-quote", "Quotations/Lift repair Hillside Tower.md", "# Quotation\nHillside Tower\nNew door motor and rope for lift 2, RM 17,400. The lift is out of use for three days."),
    ("sales-oct", "Reports/Sales report October 2026.md", "# Sales report October 2026\nSales were RM 184,200. The north grew, the east fell because two shops closed. Top seller was the folding table."),
    ("sales-nov", "Reports/Sales report November 2026.md", "# Sales report November 2026\nSales were RM 203,950. The east came back after the new shop opened. Top seller was the desk lamp."),
    ("safety-report", "Reports/Forklift accident in bay 3.md", "# Report: forklift accident in bay 3\nA forklift hit a rack on 4 May. Nobody was hurt. The driver could not see past the load. We painted walkways and fixed a mirror."),
    ("survey-report", "Reports/Customer survey 2026.md", "# Customer survey 2026\n212 answers. People like the fast reply. They complain about late deliveries on Mondays and about invoices with the wrong address."),
    ("energy-report", "Reports/Electricity use of the warehouse.md", "# Electricity use of the warehouse\nThe freezers use 61 percent. Lamps are left on at night in bay 5. LED lamps would save about RM 900 a month."),
    ("comp-report", "Reports/What the other storage firms charge.md", "# What the other storage firms charge\nFive competitors, prices per pallet per week from RM 32 to RM 47. Two of them add a fee for the first in and last out."),
    ("exhibition-report", "Reports/After the trade fair in Penang.md", "# After the trade fair in Penang\nWe met 84 people, 19 want a price. The stand was too small and the banner fell twice. Next year we need a table with samples."),
    ("staff-min", "Minutes/Staff meeting 12 January.md", "# Minutes: staff meeting 12 January\nLeave must be asked for two weeks before. The pantry gets a new kettle. Farid leads the fire drill."),
    ("board-min", "Minutes/Board meeting March.md", "# Minutes: board meeting March\nThe directors agreed to borrow for a second truck and to stop the weekend shift from June."),
    ("supplier-min", "Minutes/Call with the carton supplier.md", "# Minutes: call with the carton supplier\nThey raise the price by 6 percent from April. We can hold the old price if we order 20,000 boxes now."),
    ("site-min", "Minutes/Site visit at the new warehouse.md", "# Minutes: site visit at the new warehouse\nThe ramp is too steep for the trolleys. The builder will change it before the rain. The toilets have no water yet."),
    ("rent-contract", "Contracts/Rent of shop lot 14.md", "# Tenancy agreement for shop lot 14\nThree years, RM 4,200 a month, two months of deposit. The tenant paints the front. Either side may leave with three months of notice."),
    ("cleaner-contract", "Contracts/Cleaning service agreement.md", "# Agreement for cleaning\nFive evenings a week, floors, toilets and pantry. The cleaner brings the machine, we buy the soap."),
    ("nda-contract", "Contracts/Confidentiality with Eastfield Labs.md", "# Confidentiality agreement with Eastfield Labs\nBoth sides keep the recipe and the test results secret for five years. Copies are destroyed at the end."),
    ("driver-contract", "Contracts/Part time driver.md", "# Contract for a part time driver\nThree days a week, RM 14 an hour, own licence class D. The van stays at the depot at night."),
    ("late-letter", "Letters/Late panels.md", "# Letter to the panel supplier\nThe wall panels were promised for 1 September and are still not here. Please give us a firm date this week, or we must buy elsewhere."),
    ("pay-letter", "Letters/Reminder for unpaid invoices.md", "# Payment reminder\nThree invoices are more than sixty days old. Please pay them by Friday, or tell us when we can expect the money. We value working with you."),
    ("sorry-letter", "Letters/Sorry for the broken glass.md", "# Letter to a customer\nWe are sorry that eleven of the glasses arrived broken. New ones leave today, free of charge. We changed how we pack them."),
    ("bank-letter", "Letters/Loan for the second truck.md", "# Letter to the bank\nWe ask for a loan of RM 180,000 for a second truck. Orders grew by a third this year and we turn work away each week."),
    ("council-letter", "Letters/Permit for the signboard.md", "# Letter to the city council\nWe ask for a permit for a lit signboard of three by one metre above our door. Drawings are attached."),
    ("resign-letter", "Letters/Reference for Aina.md", "# Reference letter\nAina (made up) worked in our accounts team for four years. She closed each month on time and taught two new people."),
    ("price-2026", "Price lists/Price list 2026.md", "# Price list 2026\nDry storage RM 38 per pallet, chilled RM 61, frozen RM 79. Handling in and out RM 6."),
    ("price-parts", "Price lists/Spare parts for pumps.md", "# Spare parts for pumps\nSeal kit RM 45, impeller RM 210, motor RM 890, float switch RM 60."),
    ("open-check", "Checklists/Opening the shop in the morning.md", "# Opening the shop in the morning\nLights, alarm off, cash float RM 300, wipe the counter, put the sign out, check the fridge."),
    ("van-check", "Checklists/Van before leaving.md", "# Van check before leaving\nTyres, oil, brake lights, load tied down, delivery papers, water for the driver."),
    ("hire-check", "Checklists/First day of a new colleague.md", "# First day of a new colleague\nDesk, laptop, key card, lunch with the team, safety walk, who to ask."),
    ("close-check", "Checklists/Month end closing for accounts.md", "# Month end closing\nBank matched, supplier statements, stock value, accruals, send the numbers by day five."),
    ("return-sop", "Procedures/How to handle returned goods.md", "# How to handle returned goods\nCheck the invoice, look for damage, take a photo, put it on the red shelf, tell accounts to write a credit note the same day."),
    ("stock-sop", "Procedures/Counting stock every quarter.md", "# Counting stock every quarter\nTwo people count each aisle, one writes. Differences over five pieces are counted again by somebody else."),
    ("complaint-sop", "Procedures/When a customer complains.md", "# When a customer complains\nListen, say sorry once, write it down, give a date for the answer, and call back even if there is no news."),
    ("fire-sop", "Procedures/What to do in a fire.md", "# What to do in a fire\nPress the alarm, leave by the nearest door, meet at the car park, do not use the lift, count the people."),
    ("backup-sop", "Procedures/Backup of the accounting computer.md", "# Backup of the accounting computer\nEvery evening to the small server, every Friday to a disk that goes home with the owner. Try a restore each quarter."),
    ("travel-policy", "Policies/Travel and hotel.md", "# Travel and hotel policy\nEconomy flights, hotels up to RM 280 a night, meals RM 60 a day with receipts."),
    ("leave-policy", "Policies/Annual leave.md", "# Annual leave\nFourteen days, eighteen after five years. Five days may be carried into March. No leave in the stock count week."),
    ("phone-policy", "Policies/Phones and social media at work.md", "# Phones and social media at work\nNo pictures of customers' goods. Private calls in the break. Nobody posts in the name of the firm without asking."),
    ("launch-plan", "Plans/Launch of the herbal tea.md", "# Launch of the herbal tea\nTastings in six shops in February, a poster with the farmer, samples for food writers, price RM 12.90."),
    ("hiring-plan", "Plans/Hiring for the night shift.md", "# Hiring for the night shift\nEight packers and one leader by May. Advertise at the bus station and ask our own people first."),
    ("market-plan", "Plans/Selling in Singapore.md", "# Selling in Singapore\nStart with two distributors, labels need a local address, first shipment of 400 cartons in July."),
    ("garden-plan", "Plans/Roof garden for the staff.md", "# Roof garden for the staff\nPlanters along the wall, chilli and pandan, benches made of old pallets, watering by a timer."),
    ("budget-2027", "Budgets/Budget 2027.md", "# Budget 2027\nWages RM 1.2 million, rent RM 240,000, vans RM 96,000, training RM 20,000. We keep RM 150,000 for repairs."),
    ("party-budget", "Budgets/Annual dinner.md", "# Budget for the annual dinner\nHall RM 6,000, food for 140 guests, a band, lucky draw prizes RM 3,000."),
    ("packer-ad", "Hiring/Job advert for a packer.md", "# We are looking for a packer\nMorning shift, no experience needed, RM 1,900 a month and overtime. Come with your identity card."),
    ("acc-ad", "Hiring/Job advert for an accountant.md", "# We are looking for an accountant\nTwo years of experience, knows sales tax, careful with details, Monday to Friday."),
    ("interview-form", "Hiring/Interview questions for sales people.md", "# Interview questions for sales people\nTell me about a sale you lost. How do you prepare for a visit? What do you do when the price is too high?"),
    ("training-deck", "Training/Lifting heavy boxes safely.md", "# Lifting heavy boxes safely\nBend the knees, keep the box close, turn with the feet, ask for help over 25 kilos."),
    ("excel-train", "Training/Excel for the office team.md", "# Excel for the office team\nSums, filters, pivot tables, how to lock a cell, how to find the mistake in a formula."),
    ("fair-poster", "Marketing/Poster for the harvest sale.md", "# Poster: harvest sale\nThree days only, 20 percent off rice and noodles, free bag with every RM 100."),
    ("video-script", "Marketing/Script for the coffee video.md", "# Script for the coffee video, 40 seconds\nA farmer picks a cherry, steam rises, a cup is set down. Words: slow mornings start here."),
    ("news-letter", "Marketing/Newsletter spring.md", "# Newsletter spring\nNew opening hours, meet our driver Kumar (made up), a recipe for mango rice, and how to order by phone."),
    ("ms-letter", "Surat/Surat aduan penghantaran lewat.md", "# Surat aduan penghantaran lewat\nBarang yang dipesan pada 3 Mac masih belum sampai. Sila beritahu tarikh penghantaran yang baru dalam masa dua hari."),
    ("ms-rules", "Surat/Peraturan stor sejuk.md", "# Peraturan stor sejuk\nPakai baju tebal, tutup pintu, catat suhu dua kali sehari, jangan simpan makanan sendiri."),
    ("ms-cuti", "Surat/Borang permohonan cuti.md", "# Borang permohonan cuti\nNama, jabatan, tarikh mula, tarikh tamat, sebab, tandatangan penyelia."),
    ("zh-minutes", "Zh/\u4ed3\u5e93\u642c\u8fc1\u4f1a\u8bae\u8bb0\u5f55.md", "# \u4ed3\u5e93\u642c\u8fc1\u4f1a\u8bae\u8bb0\u5f55\n\u65b0\u4ed3\u5e93\u516d\u6708\u5f00\u59cb\u642c\uff0c\u5148\u642c\u51b7\u51bb\u8d27\u7269\u3002\u53c9\u8f66\u9700\u8981\u4e24\u53f0\uff0c\u5468\u672b\u52a0\u73ed\u3002"),
    ("zh-quote", "Zh/\u8336\u53f6\u793c\u76d2\u62a5\u4ef7\u5355.md", "# \u8336\u53f6\u793c\u76d2\u62a5\u4ef7\u5355\n\u7ea2\u8272\u793c\u76d2\u4e94\u767e\u4e2a\uff0c\u6bcf\u4e2a\u5341\u516b\u5143\uff0c\u5370\u516c\u53f8\u540d\u5b57\uff0c\u4e2d\u79cb\u8282\u524d\u4ea4\u8d27\u3002"),
    ("zh-guide", "Zh/\u65b0\u5458\u5de5\u57f9\u8bad\u624b\u518c.md", "# \u65b0\u5458\u5de5\u57f9\u8bad\u624b\u518c\n\u7b2c\u4e00\u5929\u8ba4\u8bc6\u540c\u4e8b\uff0c\u7b2c\u4e8c\u5929\u5b66\u4e60\u6536\u94f6\u673a\uff0c\u7b2c\u4e09\u5929\u8ddf\u7740\u8001\u5458\u5de5\u63a5\u5f85\u987e\u5ba2\u3002"),
]  # fmt: skip

Ask = tuple[str, str]
#: The bar was chosen on these.
TUNE: list[Ask] = [
    ("did we ever write a proposal for a hospital fridge room", "cold-proposal"), ("quote for chairs for a college", "chair-quote"), ("something about a forklift accident", "safety-report"), ("letter asking the bank for a loan", "bank-letter"),
    ("sales report for November", "sales-nov"), ("tenancy agreement for a shop", "rent-contract"), ("checklist for the van", "van-check"), ("policy for business travel", "travel-policy"), ("job advert for an accountant", "acc-ad"), ("script for a coffee video", "video-script"),
    ("how do we count the stock", "stock-sop"), ("roof garden", "garden-plan"), ("training on lifting boxes", "training-deck"), ("borang cuti", "ms-cuti"), ("\u65b0\u5458\u5de5\u57f9\u8bad", "zh-guide"),
]  # fmt: skip
TUNE_NEVER = [
    "proposal for a swimming pool at a hotel", "quotation for wedding flowers", "report on the trademark dispute", "letter to a landlord about noise", "checklist for scuba diving", "training on first aid for snake bites", "policy for bringing pets to work",
    "contract with a football player", "price list for haircuts", "video about a volcano",
]  # fmt: skip
#: The first run. Known when the rule was changed, so not reported any more.
FIRST: list[Ask] = [
    ("I need a proposal to move a law office", "office-proposal"), ("have I offered solar panels for a roof before", "solar-proposal"), ("security camera proposal for a school", "cctv-proposal"), ("website for a bakery", "web-proposal"), ("proposal to run a factory canteen", "catering-proposal"),
    ("quotation for servicing air conditioners at a clinic", "aircon-quote"), ("price for printing brochures", "print-quote"), ("epoxy flooring quote", "floor-quote"), ("hiring buses for a staff trip", "bus-quote"), ("lift repair", "lift-quote"),
    ("October sales report", "sales-oct"), ("results of the customer survey", "survey-report"), ("how much electricity the warehouse uses", "energy-report"), ("what do competitors charge for storage", "comp-report"), ("report after a trade fair", "exhibition-report"),
    ("minutes of the board about the second truck", "board-min"), ("notes from the call with the carton supplier", "supplier-min"), ("site visit notes for the new warehouse ramp", "site-min"), ("agreement with a cleaning company", "cleaner-contract"), ("confidentiality agreement", "nda-contract"),
    ("contract for a part-time driver", "driver-contract"), ("complain to a supplier about late panels", "late-letter"), ("reminder letter for unpaid invoices", "pay-letter"), ("apology to a customer for broken glasses", "sorry-letter"), ("ask the council for a signboard permit", "council-letter"),
    ("reference letter for somebody who leaves", "resign-letter"), ("our storage price list", "price-2026"), ("spare parts prices for pumps", "price-parts"), ("steps to open the shop in the morning", "open-check"), ("month end closing list for accounts", "close-check"),
    ("procedure for returned goods", "return-sop"), ("what to do when a customer complains", "complaint-sop"), ("annual leave rules", "leave-policy"), ("launching a new tea", "launch-plan"), ("plan for selling in Singapore", "market-plan"), ("budget for the annual dinner", "party-budget"),
    ("interview questions for a sales person", "interview-form"), ("surat aduan barang lewat sampai", "ms-letter"), ("\u8336\u53f6\u793c\u76d2\u7684\u62a5\u4ef7", "zh-quote"), ("\u4ed3\u5e93\u642c\u8fc1", "zh-minutes"),
]  # fmt: skip
FIRST_NEVER = [
    "proposal for a hotel laundry", "proposal to paint a bridge", "quotation for concert lighting", "quote for dental implants", "report on bird migration", "minutes of the wedding committee", "contract for renting a boat", "letter to a member of parliament",
    "price list for piano lessons", "checklist for a camping trip", "procedure for landing a drone", "policy on parental leave for fathers", "launch of a perfume", "budget for a film festival", "job advert for a nurse", "interview questions for a chef",
    "training for beekeepers", "poster for a chess tournament", "surat jemputan kahwin", "\u6e38\u6cf3\u6c60\u7ef4\u4fee\u5408\u540c",
]  # fmt: skip

#: These are reported.
ASKED: list[Ask] = [
    ("vaccine fridge with alarms for a clinic or hospital", "cold-proposal"), ("relocating an office over a weekend", "office-proposal"), ("rooftop solar for a mill", "solar-proposal"), ("cameras at a school gate", "cctv-proposal"), ("cake shop website with an order form", "web-proposal"),
    ("lunch for factory workers", "catering-proposal"), ("stacking chairs price", "chair-quote"), ("aircon servicing quotation", "aircon-quote"), ("quotation for folded brochures", "print-quote"), ("what did we quote for the mill floor", "floor-quote"),
    ("coach hire for the beach trip", "bus-quote"), ("elevator rope and door motor quotation", "lift-quote"), ("how were sales in October", "sales-oct"), ("incident report about a forklift", "safety-report"), ("what customers complain about in the survey", "survey-report"),
    ("power use of the freezers", "energy-report"), ("competitor prices per pallet", "comp-report"), ("Penang trade fair write-up", "exhibition-report"), ("January staff meeting minutes", "staff-min"), ("board decision on the weekend shift", "board-min"),
    ("carton price increase", "supplier-min"), ("problems we saw at the new warehouse", "site-min"), ("lease for a shop lot", "rent-contract"), ("NDA with a lab", "nda-contract"), ("letter chasing a supplier for wall panels", "late-letter"),
    ("chasing customers who have not paid", "pay-letter"), ("bank loan for a truck", "bank-letter"), ("frozen and chilled storage prices", "price-2026"), ("safety check of the van tyres and lights", "van-check"), ("onboarding a new colleague on day one", "hire-check"),
    ("credit note for returned goods", "return-sop"), ("fire evacuation steps", "fire-sop"), ("backing up the accounts computer", "backup-sop"), ("hotel limits for business trips", "travel-policy"), ("rules for using phones at work", "phone-policy"),
    ("recruiting packers for the night shift", "hiring-plan"), ("wages and rent for next year's budget", "budget-2027"), ("spreadsheet class with pivot tables", "excel-train"), ("peraturan bilik sejuk", "ms-rules"), ("培训新员工的手册", "zh-guide"),
]  # fmt: skip
NEVER = [
    "proposal for cameras on a fishing boat", "proposal for a children's playground", "quotation for a swimming pool cover", "quotation for repairing a violin", "report about a flood in the car park", "report on staff parking fines", "minutes of the parents association",
    "contract with a wedding singer", "letter to the tax office about a refund", "letter inviting a speaker", "price list for bicycle hire", "checklist before a flight", "procedure for cleaning a fish tank", "policy on smoking", "plan for opening a cinema",
    "budget for a hospital wing", "job advert for a pilot", "training on sign language", "surat permohonan biasiswa", "餐厅菜单设计",
]  # fmt: skip


def score(asked: list[Ask], never: list[str], store: Any, ids: dict[str, str]) -> dict[str, Any]:
    first = three = said_yes = right_yes = 0
    misses, wrong = [], []
    for question, right in asked:
        got = store.before(question, "person")
        names = [ids[i["id"]] for i in got["items"]]
        first += names[:1] == [right]
        three += right in names[:3]
        said_yes += got["yes"]
        right_yes += got["yes"] and names[0] == right
        if right not in names[:3] or not got["yes"] or names[0] != right:
            misses.append((question, right, [(n, i["fit"], i["yes"]) for n, i in zip(names, got["items"], strict=True)]))
    for question in never:
        got = store.before(question, "person")
        if got["yes"]:
            wrong.append((question, ids[got["items"][0]["id"]], got["items"][0]["fit"]))
    return {"questions": len(asked), "first": first, "in the first 3": three, "said yes": said_yes, "yes with the right one first": right_yes, "never made": len(never), "wrong yes": len(wrong), "misses": misses, "wrong": wrong}


def fill(folder: Path) -> tuple[Any, dict[str, str]]:
    from CortexOS.crew import activity, find_index, past_work
    from tests.crew_past_dev import bring

    activity.configure(folder)
    find_index.configure(folder)
    store = past_work.configure(folder)
    bring([(path, text.encode(), "2026-06-01") for _id, path, text in DOCS])
    by_title = {path.rsplit("/", 1)[-1][:-3]: i for i, path, _t in DOCS}
    return store, {d["id"]: by_title[d["title"]] for at in (0, 100) for d in store.documents("person", offset=at)["items"]}


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        store, ids = fill(Path(folder))
        print(len(DOCS), "documents,", len(ids), "kept apart")
        for name, asked, never in [("tune", TUNE, TUNE_NEVER), ("first", FIRST, FIRST_NEVER)] + ([] if "--tune" in sys.argv else [("reported", ASKED, NEVER)]):
            got = score(asked, never, store, ids)
            print(name, {k: v for k, v in got.items() if k not in {"misses", "wrong"}})
            for row in got["misses"]:
                print("  not first with a yes:", row)
            for row in got["wrong"]:
                print("  wrong yes:", row)
        store.close()


if __name__ == "__main__":
    main()
