"""
FRIA Drafting Assistant - web app.

Walks a public-sector deployer through drafting an Article 27 Fundamental
Rights Impact Assessment for a high-risk AI system. Combines their wizard
answers with the published model card data already sitting in the LLM-FRIA
ontology, runs it through the SHACL checks, and spits out a FRIA document.

Every wizard step is GET to show the form, POST to save answers and
redirect to the next one - didn't re-explain that in each route below,
just flagged whatever's actually different about that step.
"""

import os



import re
from datetime import date, timedelta
from io import BytesIO

from flask import Flask, Response, render_template, request, redirect, url_for, session
from xhtml2pdf import pisa

import fria_engine as engine  # ontology/SHACL/SPARQL stuff lives there

app = Flask(__name__)
# Random secret key per restart - fine for a dissertation demo, we don't
# care about surviving a restart with sessions intact.
app.secret_key = os.environ.get("FRIA_SECRET_KEY", os.urandom(24))

STEP_NAMES = ["AI system", "Legal basis", "Process", "Affected persons", "Oversight", "Review"]



def _form_data():
    """Wizard answers collected so far for this visitor, empty dict on first hit."""
    return session.setdefault("form", {})


@app.route("/")
def index():
    has_draft = bool(session.get("model_uri"))

    return render_template("index.html", has_draft=has_draft)


@app.route("/restart")
def restart():
    session.clear()
    return redirect(url_for("index"))


@app.route("/wizard/model", methods=["GET", "POST"])
def wizard_model():
    # which model are they deploying - options come from the model card files
    models = engine.discover_models()
    if request.method == "POST":


        session["model_uri"] = request.form.get("model_uri")
        session.pop("deployment_id", None)  # starting a new model = new draft
        return redirect(url_for("wizard_legal"))
    return render_template(
        "wizard_model.html",
        models=models,
        selected=session.get("model_uri"),
        steps=STEP_NAMES,
        current_step=0,
    )




@app.route("/wizard/legal", methods=["GET", "POST"])
def wizard_legal():
    # deployer identity + legal basis - Art 27 needs to know who's deploying
    # and under what legal authority. no model picked yet -> back to step 1
    if not session.get("model_uri"):
        return redirect(url_for("wizard_model"))
    form = _form_data()
    if request.method == "POST":
        form.update({
            "org_name": request.form.get("org_name", "").strip(),

            "system_name": request.form.get("system_name", "").strip(),
            "is_public_authority": request.form.get("is_public_authority"),
            "annex_category": request.form.get("annex_category"),
            "adaptation_type": request.form.get("adaptation_type"),
            "legal_basis": request.form.get("legal_basis"),
            "is_ai_necessary": request.form.get("is_ai_necessary"),
            "contact_name": request.form.get("contact_name", "").strip(),
            "contact_role": request.form.get("contact_role", "").strip(),
            "contact_email": request.form.get("contact_email", "").strip(),
        })



        session.modified = True
        return redirect(url_for("wizard_process"))
    return render_template(
        "wizard_legal.html",
        form=form,
        annex_categories=engine.discover_annex_categories(),
        adaptation_types=engine.ADAPTATION_TYPES,
        legal_bases=engine.LEGAL_BASES,
        steps=STEP_NAMES,
        current_step=1,
    )





@app.route("/wizard/process", methods=["GET", "POST"])
def wizard_process():
    # what decision the AI supports, how often, at what stage - Art 27(a)/(b)
    if not session.get("model_uri"):
        return redirect(url_for("wizard_model"))
    form = _form_data()
    if request.method == "POST":
        form.update({
            "supports_decision": request.form.get("supports_decision", "").strip(),
            "deployment_start_date": request.form.get("deployment_start_date", ""),
            "deployment_end_date": request.form.get("deployment_end_date", ""),
            "deployment_frequency": request.form.get("deployment_frequency"),

            "can_trigger_legal_consequences": request.form.get("can_trigger_legal_consequences"),
            "decision_stage": request.form.get("decision_stage"),
        })
        session.modified = True
        return redirect(url_for("wizard_affected"))
    return render_template(
        "wizard_process.html",
        form=form,
        frequencies=engine.FREQUENCIES,
        decision_stages=engine.DECISION_STAGES,

        today=date.today().isoformat(),
        steps=STEP_NAMES,
        current_step=2,
    )


@app.route("/wizard/affected", methods=["GET", "POST"])
def wizard_affected():
    # who's affected - Art 27(c)
    if not session.get("model_uri"):
        return redirect(url_for("wizard_model"))
    form = _form_data()
    if request.method == "POST":



        form.update({
            "children_involved": request.form.get("children_involved"),
            "ai_disclosure": request.form.get("ai_disclosure"),
            "non_ai_alternative": request.form.get("non_ai_alternative"),
        })
        session.modified = True
        return redirect(url_for("wizard_governance"))
    return render_template(
        "wizard_affected.html",
        form=form,



        steps=STEP_NAMES,
        current_step=3,
    )


@app.route("/wizard/governance", methods=["GET", "POST"])
def wizard_governance():
    # oversight, staff training, appeals, monitoring - Art 27(e)/(f)
    if not session.get("model_uri"):
        return redirect(url_for("wizard_model"))



    form = _form_data()
    if request.method == "POST":
        form.update({
            "oversight_level": request.form.get("oversight_level"),
            "staff_training": request.form.get("staff_training"),
            "individual_explanation": request.form.get("individual_explanation"),
            "appeal_mechanism": request.form.get("appeal_mechanism"),
            "withdrawal_procedure": request.form.get("withdrawal_procedure"),
            "systemic_monitoring": request.form.get("systemic_monitoring"),
            "next_review_date": request.form.get("next_review_date", ""),
        })
        session.modified = True
        return redirect(url_for("wizard_review"))

    return render_template(
        "wizard_governance.html",
        form=form,
        oversight_levels=engine.OVERSIGHT_LEVELS,
        default_review_date=(date.today() + timedelta(days=365)).isoformat(),
        steps=STEP_NAMES,
        current_step=4,
    )


def _deployment_id():
    """One stable URI for this visitor's draft, for the life of their session
    - otherwise every page reload would mint a new deployment."""
    if "deployment_id" not in session:



        session["deployment_id"] = engine.new_deployment_uri()
    return session["deployment_id"]


@app.route("/wizard/review")
def wizard_review():
    # turn the wizard answers into RDF (same shape as the deployment section
    # in gpt4-welfare-modelcard.ttl, just built for us instead of by hand)
    # and run it through SHACL so the visitor sees what's still missing
    model_uri = session.get("model_uri")
    if not model_uri:
        return redirect(url_for("wizard_model"))


    form = _form_data()
    deployment_uri = _deployment_id()
    dep_graph = engine.build_deployment_graph(deployment_uri, model_uri, form)
    report = engine.run_compliance_check(dep_graph, model_uri)
    escalations = engine.get_deployment_risk_escalations(dep_graph)
    return render_template(
        "review.html",
        model=engine.get_model(model_uri),
        form=form,
        report=report,
        escalations=escalations,
        steps=STEP_NAMES,



        current_step=5,
    )


def _document_context():
    # everything templates/_document_body.html needs: the risk register
    # filtered to the deployer's Annex III category, plus rollups of
    # affected groups / Charter rights / mitigations across those risks.
    # shared by /document and /document.pdf so they show the same numbers.
    model_uri = session.get("model_uri")
    if not model_uri:
        return None
    form = _form_data()
    model = engine.get_model(model_uri)
    annex = engine.get_annex_category(form.get("annex_category"))

    permitted_uses, prohibited_uses = engine.get_model_use_policy(model_uri)
    training_data_source = engine.get_model_training_data_source(model_uri)

    all_risks = engine.get_model_risks(model_uri)
    annex_uri = annex["uri"] if annex else None
    # risks not tagged for this Annex III category get pushed down into
    # "other risks" further in the document rather than dropped entirely
    primary_risks = [
        r for r in all_risks
        if any(a["uri"] == annex_uri for a in r["annex_categories"])
    ] if annex_uri else all_risks



    other_risks = [r for r in all_risks if r not in primary_risks]

    # dedup'd list of everyone put at risk, Art 27(c)
    affected_groups = []
    for r in primary_risks:
        for g in r["groups"]:
            if g not in affected_groups:
                affected_groups.append(g)

    # most-threatened Charter rights first
    rights_counts = {}
    for r in primary_risks:
        for right in r["rights"]:

            rights_counts[right] = rights_counts.get(right, 0) + 1
    top_rights = sorted(rights_counts.items(), key=lambda kv: -kv[1])

    # dedup'd mitigations across the relevant risks, Art 27(f)
    mitigations = []
    for r in primary_risks:
        for m in r["mitigations"]:
            if m not in mitigations:
                mitigations.append(m)

    # re-run the same check as the review page so the document can also
    # say whether it's compliant
    deployment_uri = _deployment_id()
    dep_graph = engine.build_deployment_graph(deployment_uri, model_uri, form)

    report = engine.run_compliance_check(dep_graph, model_uri)

    # pull in Section 8 re-scoring so the risk table shows baseline vs.
    # effective severity/likelihood side by side, not just the generic rating
    escalations_by_risk = {e["risk_uri"]: e for e in engine.get_deployment_risk_escalations(dep_graph)}
    for r in all_risks:
        e = escalations_by_risk.get(r["uri"])
        if e:
            r["effective_severity"] = e["effective_severity"]
            r["effective_likelihood"] = e["effective_likelihood"]
            r["adjustment_reason"] = e["reason"]

    return dict(



        form=form,
        model=model,
        annex=annex,
        permitted_uses=permitted_uses,
        prohibited_uses=prohibited_uses,
        training_data_source=training_data_source,
        primary_risks=primary_risks,
        other_risks=other_risks,
        affected_groups=affected_groups,
        top_rights=top_rights,
        mitigations=mitigations,



        report=report,
        label_for=engine.label_for,
        generated_on=date.today().isoformat(),
    )


@app.route("/document")
def document():
    ctx = _document_context()
    if ctx is None:
        return redirect(url_for("wizard_model"))
    return render_template("document.html", **ctx)


@app.route("/document.pdf")

def document_pdf():
    # same document, PDF-only template, converted with xhtml2pdf so it
    # downloads directly instead of going through the browser print dialog
    ctx = _document_context()
    if ctx is None:
        return redirect(url_for("wizard_model"))
    html = render_template("document_pdf.html", **ctx)
    pdf_buffer = BytesIO()
    pisa.CreatePDF(html, dest=pdf_buffer)
    raw_name = ctx["form"].get("system_name") or ctx["model"]["label"] or "document"
    safe_name = re.sub(r"[^A-Za-z0-9-]+", "-", raw_name).strip("-") or "document"
    filename = f"FRIA-{safe_name}.pdf"
    return Response(

        pdf_buffer.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if __name__ == "__main__":
    app.run(debug=True)
