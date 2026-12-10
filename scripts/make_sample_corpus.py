"""Generate the synthetic coursework insurance corpus (fictional, not UBL)."""
from pathlib import Path
import sys
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth

BANNER = "SYNTHETIC TEACHING DATASET - NOT A REAL INSURANCE POLICY"
DOCUMENTS = {
"synthetic_motor_policy.pdf": [
["SYNTHETIC MOTOR POLICY", "1. Eligibility, period and covered risks", "The policy period is 12 months from the schedule start date. The vehicle must be Pakistan-registered, roadworthy, and used for its declared purpose; the named driver must hold a valid licence for that class. A 14-day cooling-off period applies if no claim has been made and no benefit used.", "Cover includes accidental collision, fire, theft, third-party bodily injury or property damage, and windscreen damage up to the schedule limit. Comprehensive cover applies in Pakistan unless a cross-border extension is written into the schedule.", "2. Flood and exclusions", "Damage caused by flooding or rising water is excluded unless the optional flood endorsement appears in the schedule. Wear and tear, gradual deterioration, mechanical or electrical breakdown, and ordinary tyre damage are excluded. Tell the insurer about material vehicle modifications before use; an undisclosed modification may reduce or invalidate a claim."],
["SYNTHETIC MOTOR POLICY - CLAIMS", "Damage caused by flooding is excluded unless the optional endorsement applies.", "3. Excess and notice", "The standard accidental-damage excess is PKR 20,000 per event; the schedule may differ. Notify the insurer as soon as possible and within 24 hours of an accident or theft. Notify police promptly after theft, injury, or a serious accident and keep the report number.", "4. Documents and settlement", "Submit the signed claim form, original driving licence, vehicle registration document, repair estimate, and applicable police report. Approved claims are settled through an authorised repairer or as cash based on assessed loss, less the excess.", "5. Rejection grounds", "A claim may be rejected for driving without a valid licence, driving under the influence, deliberate loss, fraud, an excluded cause, unpaid premium, material facts withheld, late notice preventing investigation, or use outside the declared purpose."]],
"synthetic_home_policy.pdf": [
["SYNTHETIC HOME POLICY", "1. Eligibility and insured property", "Cover applies to an owner-occupied home or a rented home with a valid written tenancy agreement. The schedule states whether the building, contents, or both are insured. Contents include ordinary furniture, appliances, clothing, and personal effects.", "2. Covered events and theft", "Building and contents are covered for sudden fire, lightning, storm, and theft following forcible entry. Theft requires locked doors and windows and reasonable security. Report theft to police and keep the incident number.", "3. Valuables and unoccupancy", "Jewellery and valuables are covered up to 15% of the contents sum insured, with a 10% per-item limit unless separately scheduled. Tell the insurer if the home will be unoccupied for more than 45 consecutive days. Theft and escape-of-water cover is suspended from day 46 until occupation resumes."],
["SYNTHETIC HOME POLICY - CLAIMS", "4. Exclusions and excess", "Flood and rising water, war, nuclear risk, deliberate damage by the insured, damp, gradual deterioration, and subsidence are excluded. The standard contents excess is PKR 10,000; the schedule may differ. A specific laptop-theft excess is not stated unless separately scheduled.", "5. Claim evidence", "Notify the insurer within 48 hours of discovering damage, or as soon as reasonably possible. Provide the claim form, proof of ownership where available, photographs, repair estimates, and police report for theft. Keep damaged property for inspection where practical.", "6. Settlement and accommodation", "The insurer may arrange repair or pay assessed repair/replacement cost less excess. If covered building damage makes the home uninhabitable, reasonable temporary accommodation is covered for up to 30 days, capped at 10% of the building sum insured."]],
"synthetic_travel_policy.pdf": [
["SYNTHETIC TRAVEL POLICY", "1. Trip and duration", "The schedule states whether travel is domestic or international and the declared dates. A single trip may last no more than 30 days. Domestic cover applies within Pakistan; international cover applies outside Pakistan. Request a written extension before the scheduled return; without acceptance, cover ends at expiry.", "2. Medical and personal accident benefits", "Eligible emergency medical treatment is covered up to USD 50,000 per person for international trips and PKR 500,000 for domestic trips. Personal accident benefit is up to USD 10,000 internationally and PKR 500,000 domestically, subject to schedule terms.", "3. Emergency evacuation", "Evacuation to the nearest suitable hospital is covered when medically necessary and approved by the assistance provider and treating doctor. Costs from refusing medically advised evacuation or choosing an unapproved facility are not covered."],
["SYNTHETIC TRAVEL POLICY - CONDITIONS", "4. Medical conditions and advisories", "A pre-existing condition is excluded unless declared before travel and accepted in writing; extra premium may apply. Trips to destinations under an active government travel advisory are excluded. War, civil unrest, and deliberate unlawful acts are excluded.", "5. Claims", "Contact the assistance provider immediately for a medical emergency. Notify the insurer within 48 hours or as soon as reasonably possible. Medical claims require the original hospital invoice, treating doctor's report, proof of payment, passport, itinerary, and claim form.", "6. Cooling-off and limits", "A 14-day cooling-off period applies if the trip has not started and no claim or benefit was used. Limits are examples only; the schedule controls. This policy concerns travel benefits and does not insure spacecraft or spacecraft property."]],
"synthetic_dataset_scope.pdf": [
["SYNTHETIC DATASET - SCOPE", "Generated for MLOps Assignment 03 on 2026-12-09. The corpus contains only the fictional motor, home, and travel policies. No insurer, customer, or real policy is represented. All amounts, benefits, conditions, and claims procedures were invented for reproducible coursework evaluation.", "This corpus does not contain individual premium quotes, vehicle-specific rates, insurer-wide claim settlement ratios, age-specific home discounts, or a separately scheduled laptop deductible. Those answers cannot be derived here. Real schedules control real insurance; this dataset is not insurance advice."],
["SYNTHETIC DATASET - OUT OF SCOPE", "Live cryptocurrency prices, weather forecasts, current sports results, recipes, and general internet answers are outside this insurance-policy corpus and must be declined by the RAG system.", "Spacecraft are not insured objects in this corpus; no spacecraft policy terms, premium, or claim process are provided. A spacecraft question should be treated as outside scope and abstained from. These scope notes do not create real insurance cover."]]
}
def _draw(c, lines, page, pages, title):
    width,height=A4
    c.setFont("Helvetica-Bold",7); c.drawString(38,height-24,BANNER)
    c.setFont("Helvetica",8); c.drawRightString(width-38,22,f"{title} | page {page} of {pages}")
    y=height-52; maxw=width-76
    for item in lines:
        heading=item[:1].isdigit() and "." in item[:3] or item.startswith("SYNTHETIC ")
        font="Helvetica-Bold" if heading else "Helvetica"; size=10 if heading else 9
        c.setFont(font,size); row=""
        for word in item.split():
            test=(row+" "+word).strip()
            if stringWidth(test,font,size)>maxw and row:
                c.drawString(38,y,row); y-=13; row=word
            else: row=test
        if row: c.drawString(38,y,row); y-=16 if heading else 12
        y-=5
    c.setFont("Helvetica-Oblique",7); c.drawString(38,36,"Fictional coursework material, not real coverage or insurance advice.")
def build(output_dir: Path):
    output_dir.mkdir(parents=True,exist_ok=True); paths=[]
    for name,pages in DOCUMENTS.items():
        path=output_dir/name; c=canvas.Canvas(str(path),pagesize=A4)
        for n,lines in enumerate(pages,1): _draw(c,lines,n,len(pages),name); c.showPage()
        c.save(); paths.append(path)
    return paths
if __name__=="__main__":
    target=Path(sys.argv[1]) if len(sys.argv)>1 else Path("data/sample")
    for p in build(target): print(f"wrote {p}")
