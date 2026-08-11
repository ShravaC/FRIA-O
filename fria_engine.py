"""
Reads the LLM-FRIA ontology and the published model cards, takes the answers from the wizard and uses them to build an RDF graph for that particular deployment, runs the SHACL check on it, and then puts together the information needed for the Article 27 FRIA document.

There’s no Flask stuff in here, `app.py` is the only thing that calls this module. Basically it does three things:

1. Reads the `.ttl` files and turns the stuff we need into normal Python lists/dicts for the templates (`discover_*` / `get_*` functions).
2. Builds a small RDF graph from the wizard answers (`build_deployment_graph`). It follows roughly the same structure as the deployment section in `gpt4-welfare-modelcard.ttl`, except it is generated from the wizard instead of being written out manually.
3. Runs the SHACL validation on that graph (`run_compliance_check`), pretty much the same way `validate_fria.py` does it for the static example file.

"""

import re
import uuid
from pathlib import Path


from rdflib import Graph, Namespace, URIRef, BNode, Literal, RDF, RDFS, XSD
from pyshacl import validate as shacl_validate

BASE_DIR = Path(__file__).parent
ONTOLOGY_FILE = BASE_DIR / "llm-fria-ontology-fixed.ttl"
SHAPES_FILE = BASE_DIR / "fria-validation-shapes.ttl"
# add a .ttl here to add a model choice to the wizard (README "Step 4")
MODEL_CARD_FILES = [
    BASE_DIR / "gpt4-welfare-modelcard.ttl",
    BASE_DIR / "mistral-asylum-modelcard.ttl",

]

# same namespaces as the @prefix lines in the .ttl files, just usable from Python
FRIA = Namespace("https://w3id.org/llm-fria#")
EX = Namespace("https://example.org/modelcards/")
DPV = Namespace("https://w3id.org/dpv#")
SH = Namespace("http://www.w3.org/ns/shacl#")
VCARD = Namespace("http://www.w3.org/2006/vcard/ns#")

# tacked onto every SPARQL string below - mirrors fria-competency-queries.sparql



PREFIXES = """
PREFIX rdf:       <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs:      <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos:      <http://www.w3.org/2004/02/skos/core#>
PREFIX dpv:       <https://w3id.org/dpv#>
PREFIX risk:      <https://w3id.org/dpv/risk#>
PREFIX eu-rights: <https://w3id.org/dpv/legal/eu/rights#>
PREFIX fria:      <https://w3id.org/llm-fria#>
PREFIX ex:        <https://example.org/modelcards/>
PREFIX dct:       <http://purl.org/dc/terms/>
PREFIX xsd:       <http://www.w3.org/2001/XMLSchema#>
"""

# <select> options for the wizard forms - lifted from the ontology's own


# "Accepted values" rdfs:comment lists (llm-fria-ontology-fixed.ttl)

ADAPTATION_TYPES = [
    ("offTheShelf", "Off-the-shelf (no adaptation)"),
    ("fineTuned", "Fine-tuned on domain data"),
    ("promptEngineered", "Prompt-engineered / instructed"),
    ("RAG", "Retrieval-Augmented Generation"),
    ("hybrid", "Hybrid (multiple adaptation methods)"),
]

LEGAL_BASES = [
    ("PublicInterestOrTask", "Performance of a task in the public interest (Art. 6(1)(e) GDPR)"),
    ("LegalObligation", "Compliance with a legal obligation (Art. 6(1)(c) GDPR)"),



    ("Consent", "Consent of the data subject (Art. 6(1)(a) GDPR)"),
    ("Contract", "Performance of a contract (Art. 6(1)(b) GDPR)"),
]

FREQUENCIES = [
    ("perCaseDecision", "Per case / per decision"),
    ("daily", "Daily batch"),
    ("batchWeekly", "Weekly batch"),
    ("continuous", "Continuous / real-time"),
]




DECISION_STAGES = [
    ("triage", "Triage / initial sorting"),
    ("initialAssessment", "Initial assessment"),
    ("recommendation", "Recommendation to a human decision-maker"),
    ("finalDecision", "Final decision (fully automated)"),
]

OVERSIGHT_LEVELS = [
    ("humanInTheLoop", "Human-in-the-loop, a human must approve every output"),
    ("humanOnTheLoop", "Human-on-the-loop, a human can intervene but does not review every output"),
    ("fullyAutomated", "Fully automated, no human review (prohibited for most Annex III uses)"),
]

_LOOKUPS = {

    "adaptation": dict(ADAPTATION_TYPES),
    "legal_basis": dict(LEGAL_BASES),
    "frequency": dict(FREQUENCIES),
    "decision_stage": dict(DECISION_STAGES),
    "oversight": dict(OVERSIGHT_LEVELS),
}


def label_for(category, code):
    return _LOOKUPS.get(category, {}).get(code, code)


# wizard code -> controlled-vocabulary IRI (ontology Section 7). The <select>

# values stay as plain codes like "humanInTheLoop" in the HTML; these dicts
# map them to the fria: concept individuals the object properties expect.

ADAPTATION_TYPE_IRI = {
    "offTheShelf": "OffTheShelfAdaptation",
    "fineTuned": "FineTunedAdaptation",
    "promptEngineered": "PromptEngineeredAdaptation",
    "RAG": "RAGAdaptation",
    "hybrid": "HybridAdaptation",
}


FREQUENCY_IRI = {
    "perCaseDecision": "PerCaseDecisionFrequency",
    "daily": "DailyFrequency",
    "batchWeekly": "BatchWeeklyFrequency",
    "continuous": "ContinuousFrequency",
}

DECISION_STAGE_IRI = {
    "triage": "TriageStage",
    "initialAssessment": "InitialAssessmentStage",
    "recommendation": "RecommendationStage",
    "finalDecision": "FinalDecisionStage",
}




OVERSIGHT_LEVEL_IRI = {
    "fullyAutomated": "FullyAutomatedOversight",
    "humanOnTheLoop": "HumanOnTheLoopOversight",
    "humanInTheLoop": "HumanInTheLoopOversight",
}


_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def humanize(value) -> str:
    """Turn a URI or camelCase code into a readable label.

    Only a fallback - most fria: concepts already have a real rdfs:label,
    which get_model_risks etc. prefer whenever it's there. This is for the
    handful of external DPV/eu-rights terms with no local label, e.g. turning
    "https://w3id.org/dpv/risk#VeryHighSeverity" into "Very High Severity".
    """



    if value is None:
        return ""
    name = str(value)
    for sep in ("#", "/"):
        if sep in name:
            name = name.rsplit(sep, 1)[-1]
    if not name:
        return ""
    spaced = _CAMEL_RE.sub(" ", name)
    return spaced[0].upper() + spaced[1:]



# graph loading, cached - ontology and model cards don't change while the
# process is running, no reason to reparse them on every page

_base_graph = None
_shapes_graph = None


def load_base_graph():
    """Ontology + all model card files, merged into one graph, cached in
    _base_graph so it only happens once per run."""
    global _base_graph



    if _base_graph is None:
        g = Graph()
        g.parse(str(ONTOLOGY_FILE), format="turtle")
        for f in MODEL_CARD_FILES:
            g.parse(str(f), format="turtle")
        _base_graph = g
    return _base_graph


def load_shapes_graph():
    """Same idea, for fria-validation-shapes.ttl."""
    global _shapes_graph
    if _shapes_graph is None:
        g = Graph()
        g.parse(str(SHAPES_FILE), format="turtle")

        _shapes_graph = g
    return _shapes_graph


def _query(graph, sparql):
    return graph.query(PREFIXES + sparql)


# Model discovery




def discover_models():
    """Every fria:LargeLanguageModel in the loaded files, as a list of dicts -
    fills the wizard's model-choice step. Everything below is OPTIONAL so a
    model still shows up even if its card is missing a field or two."""
    g = load_base_graph()
    rows = _query(g, """
        SELECT ?model ?label ?creator ?creatorLabel ?hallucination ?hallucinationLabel
               ?explainability ?explainabilityLabel ?overconfidence ?overconfidenceLabel
               ?proxy ?friaLevel
        WHERE {
            ?model a fria:LargeLanguageModel .
            OPTIONAL { ?model rdfs:label ?label }
            OPTIONAL { ?model dct:creator ?creator . OPTIONAL { ?creator rdfs:label ?creatorLabel } }
            OPTIONAL { ?model fria:hasHallucinationRate ?hallucination . OPTIONAL { ?hallucination rdfs:label ?hallucinationLabel } }
            OPTIONAL { ?model fria:hasExplainabilityLevel ?explainability . OPTIONAL { ?explainability rdfs:label ?explainabilityLabel } }
            OPTIONAL { ?model fria:hasOverconfidenceTendency ?overconfidence . OPTIONAL { ?overconfidence rdfs:label ?overconfidenceLabel } }
            OPTIONAL { ?model fria:hasProxyVariables ?proxy }
            OPTIONAL { ?model fria:hasModelCard ?card . ?card fria:hasFRIAReadinessLevel ?friaLevel }
        }
    """)



    models = []
    for row in rows:
        uri = str(row.model)
        models.append({
            "uri": uri,
            "label": str(row.label) if row.label else humanize(uri),
            "creator": str(row.creatorLabel) if row.creatorLabel else (humanize(row.creator) if row.creator else "Unknown provider"),
            "hallucination_rate": str(row.hallucinationLabel) if row.hallucinationLabel else (humanize(row.hallucination) if row.hallucination else None),
            "explainability_level": str(row.explainabilityLabel) if row.explainabilityLabel else (humanize(row.explainability) if row.explainability else None),
            "overconfidence_tendency": str(row.overconfidenceLabel) if row.overconfidenceLabel else (humanize(row.overconfidence) if row.overconfidence else None),
            "proxy_variables": _to_bool(row.proxy),
            "fria_readiness_level": humanize(row.friaLevel) if row.friaLevel else None,
            "risk_count": count_model_risks(uri),
        })
    return models




def get_model(model_uri):
    for m in discover_models():
        if m["uri"] == model_uri:
            return m
    return None


def count_model_risks(model_uri):
    g = load_base_graph()
    rows = list(_query(g, f"""
        SELECT (COUNT(?r) AS ?c) WHERE {{ <{model_uri}> fria:hasFundamentalRightsRisk ?r . }}
    """))

    return int(rows[0].c) if rows else 0


def get_model_use_policy(model_uri):
    g = load_base_graph()
    permitted = [str(r.label) for r in _query(g, f"""
        SELECT ?label WHERE {{ <{model_uri}> fria:hasPermittedUseCase ?u . ?u rdfs:label ?label . }}
    """)]
    prohibited = [str(r.label) for r in _query(g, f"""
        SELECT ?label WHERE {{ <{model_uri}> fria:hasProhibitedUseCase ?u . ?u rdfs:label ?label . }}
    """)]
    return permitted, prohibited



def get_model_training_data_source(model_uri):
    g = load_base_graph()
    rows = list(_query(g, f"""
        SELECT ?src WHERE {{ <{model_uri}> fria:hasTrainingDataSource ?src . }}
    """))
    return str(rows[0].src) if rows else None


# Annex III categories



def discover_annex_categories():
    g = load_base_graph()
    rows = _query(g, """
        SELECT ?cat ?label ?notation WHERE {
            ?cat a fria:AnnexIIICategory .
            ?cat rdfs:label ?label .
            OPTIONAL { ?cat skos:notation ?notation }
        } ORDER BY ?notation
    """)
    return [
        {"uri": str(r.cat), "label": str(r.label), "notation": str(r.notation) if r.notation else ""}
        for r in rows

    ]


def get_annex_category(uri):
    for c in discover_annex_categories():
        if c["uri"] == uri:
            return c
    return None


# Risk register for a given model


def get_model_risks(model_uri):
    """Full risk register for one model - what fills the risk table in the
    generated document. Prefers each field's rdfs:label where one exists,
    falls back to humanize() otherwise. f-strings because the model URI has
    to go straight into the query text (can't parameterise SPARQL like SQL)."""
    g = load_base_graph()
    rows = _query(g, f"""
        SELECT DISTINCT ?risk ?label ?comment ?severity ?likelihood
               ?reversibility ?reversibilityLabel ?cumulative
               ?directness ?directnessLabel ?intentionality ?intentionalityLabel
               ?duration ?durationLabel ?scale ?scaleLabel ?evidence
               ?source ?sourceLabel ?sourceComment
        WHERE {{
            <{model_uri}> fria:hasFundamentalRightsRisk ?risk .
            OPTIONAL {{ ?risk rdfs:label ?label }}
            OPTIONAL {{ ?risk rdfs:comment ?comment }}
            OPTIONAL {{ ?risk dpv:hasSeverity ?severity }}
            OPTIONAL {{ ?risk dpv:hasLikelihood ?likelihood }}
            OPTIONAL {{ ?risk fria:hasRiskReversibility ?reversibility . OPTIONAL {{ ?reversibility rdfs:label ?reversibilityLabel }} }}
            OPTIONAL {{ ?risk fria:hasCumulativeRisk ?cumulative }}
            OPTIONAL {{ ?risk fria:impactDirectness ?directness . OPTIONAL {{ ?directness rdfs:label ?directnessLabel }} }}
            OPTIONAL {{ ?risk fria:impactIntentionality ?intentionality . OPTIONAL {{ ?intentionality rdfs:label ?intentionalityLabel }} }}
            OPTIONAL {{ ?risk fria:impactDuration ?duration . OPTIONAL {{ ?duration rdfs:label ?durationLabel }} }}
            OPTIONAL {{ ?risk fria:impactScale ?scale . OPTIONAL {{ ?scale rdfs:label ?scaleLabel }} }}
            OPTIONAL {{ ?risk fria:hasEvidenceSource ?evidence }}
            OPTIONAL {{ ?risk risk:hasRiskSource ?source . OPTIONAL {{ ?source rdfs:label ?sourceLabel }} OPTIONAL {{ ?source rdfs:comment ?sourceComment }} }}
        }}
    """)


    risks = []
    for row in rows:
        risk_uri = str(row.risk)
        risks.append({
            "uri": risk_uri,
            "label": str(row.label) if row.label else humanize(risk_uri),
            "comment": str(row.comment) if row.comment else "",
            "severity": humanize(row.severity) if row.severity else None,
            "likelihood": humanize(row.likelihood) if row.likelihood else None,
            "reversibility": str(row.reversibilityLabel) if row.reversibilityLabel else (humanize(row.reversibility) if row.reversibility else None),


            "cumulative": _to_bool(row.cumulative),
            "directness": str(row.directnessLabel) if row.directnessLabel else (humanize(row.directness) if row.directness else None),
            "intentionality": str(row.intentionalityLabel) if row.intentionalityLabel else (humanize(row.intentionality) if row.intentionality else None),
            "duration": str(row.durationLabel) if row.durationLabel else (humanize(row.duration) if row.duration else None),
            "scale": str(row.scaleLabel) if row.scaleLabel else (humanize(row.scale) if row.scale else None),
            "evidence": str(row.evidence) if row.evidence else None,
            "source_label": str(row.sourceLabel) if row.sourceLabel else (humanize(row.source) if row.source else None),
            "source_comment": str(row.sourceComment) if row.sourceComment else "",
            "rights": [],
            "annex_categories": [],


            "groups": [],
            "mitigations": [],
        })

    for risk in risks:
        risk["rights"] = [
            str(r.label) if r.label else humanize(r.right)
            for r in _query(g, f"""
                SELECT ?right ?label WHERE {{
                    <{risk['uri']}> fria:affectsRight ?right .
                    OPTIONAL {{ ?right rdfs:label ?label }}
                }}
            """)
        ]


        risk["annex_categories"] = [
            {"uri": str(r.cat), "label": str(r.label), "notation": str(r.notation) if r.notation else ""}
            for r in _query(g, f"""
                SELECT ?cat ?label ?notation WHERE {{
                    <{risk['uri']}> fria:relevantForAnnexIII ?cat .
                    ?cat rdfs:label ?label .
                    OPTIONAL {{ ?cat skos:notation ?notation }}
                }}
            """)
        ]
        risk["groups"] = [



            str(r.label) if r.label else humanize(r.g)
            for r in _query(g, f"""
                SELECT ?g ?label WHERE {{
                    <{risk['uri']}> fria:affectsGroup ?g .
                    OPTIONAL {{ ?g rdfs:label ?label }}
                }}
            """)
        ]
        risk["mitigations"] = [
            {"label": str(r.label) if r.label else humanize(r.m), "comment": str(r.comment) if r.comment else ""}
            for r in _query(g, f"""
                SELECT ?m ?label ?comment WHERE {{
                    <{risk['uri']}> fria:hasMitigationMeasure ?m .
                    OPTIONAL {{ ?m rdfs:label ?label }}
                    OPTIONAL {{ ?m rdfs:comment ?comment }}
                }}
            """)



        ]

    severity_order = {"Extremely High Severity": 0, "Very High Severity": 1, "High Severity": 2,
                       "Moderate Severity": 3, "Low Severity": 4}
    risks.sort(key=lambda r: severity_order.get(r["severity"], 99))
    return risks


def _to_bool(value):
    if value is None:



        return None
    return bool(value.toPython()) if hasattr(value, "toPython") else bool(value)


# Deployment graph construction + SHACL compliance check

def new_deployment_uri():
    """Fresh unique URI for a draft deployment, e.g. ".../Deployment_a1b2c3d4e5f6"
    - every RDF thing needs its own ID, same as ex:DublinWelfareDeployment is
    GPT-4's example's ID."""
    return str(EX[f"Deployment_{uuid.uuid4().hex[:12]}"])



# Section 8: deployment-specific risk escalation.
#
# The four fria:SeverityEscalationRule individuals - which risk type, which
# trigger, how many levels, severity or likelihood, the justification - all
# live in the ontology and get pulled in via SPARQL below, not hardcoded
# here. _TRIGGER_CHECKS is the one part that can't live in RDF: turning e.g.
# fria:ChildrenInvolvedTrigger into an actual check against the form dict.
# That mapping is only documented in the ontology (Section 8.3's comment),
# not machine-checkable RDF - Shape 11 in fria-validation-shapes.ttl does
# the same dispatch on the SPARQL side, so if you add a trigger here you
# need to add it there too.

_TRIGGER_CHECKS = {
    "ChildrenInvolvedTrigger": lambda form: form.get("children_involved") == "yes",

    "NoHumanOversightTrigger": lambda form: form.get("oversight_level") in ("humanOnTheLoop", "fullyAutomated"),
    "LegalConsequenceTrigger": lambda form: form.get("can_trigger_legal_consequences") == "yes",
    "NoAlternativeChannelTrigger": lambda form: form.get("non_ai_alternative") == "no",
}

_severity_scale_cache = None
_likelihood_scale_cache = None


def _scale_rank_order(scale_class_uri):
    """Every individual of a dpv:Severity/dpv:Likelihood class, sorted by
    rdf:value, read straight from the ontology's own term-type stubs - so
    "N levels up" comes from DPV's real 7-level scale, not a hardcoded list."""

    base = load_base_graph()
    rows = _query(base, f"SELECT ?s ?v WHERE {{ ?s a <{scale_class_uri}> ; rdf:value ?v . }}")
    return [str(r.s) for r in sorted(rows, key=lambda r: float(r.v))]


def _severity_scale():
    global _severity_scale_cache
    if _severity_scale_cache is None:
        _severity_scale_cache = _scale_rank_order(str(DPV.Severity))
    return _severity_scale_cache


def _likelihood_scale():
    global _likelihood_scale_cache



    if _likelihood_scale_cache is None:
        _likelihood_scale_cache = _scale_rank_order(str(DPV.Likelihood))
    return _likelihood_scale_cache


def _escalate(scale, baseline_uri, levels):
    """`levels` steps up an ordered scale, clamped at the top - a rule that
    would push past risk:ExtremelyHighSeverity just caps there instead of
    blowing up."""
    idx = scale.index(baseline_uri)
    return scale[min(idx + levels, len(scale) - 1)]



def apply_severity_escalation_rules(g, dep, model_uri, form):
    """For every fria:SeverityEscalationRule whose trigger fires against this
    form, add a fria:DeploymentRiskAssessment escalating the matching risk's
    effective severity/likelihood. If two rules fire on the same risk (say
    a severity bump from one, a likelihood bump from another) they get
    merged into one assessment instead of two competing ones."""
    base = load_base_graph()
    rule_rows = _query(base, """
        SELECT ?riskType ?trigger ?levels ?target ?justification WHERE {
            ?rule a fria:SeverityEscalationRule ;
                  fria:appliesToRiskType ?riskType ;
                  fria:triggerCondition ?trigger ;
                  fria:escalationLevels ?levels ;
                  fria:escalationTarget ?target ;
                  fria:ruleJustification ?justification .
        }
    """)



    adjustments = {}  # risk_uri -> {"severity"|"likelihood": (levels, [reasons])}
    for row in rule_rows:
        trigger_name = str(row.trigger).rsplit("#", 1)[-1]
        check = _TRIGGER_CHECKS.get(trigger_name)
        if check is None or not check(form):
            continue

        risk_type = str(row.riskType)
        risk_rows = _query(base, f"""
            SELECT ?risk WHERE {{
                <{model_uri}> fria:hasFundamentalRightsRisk ?risk .
                ?risk a <{risk_type}> .
            }}
        """)

        target = "severity" if str(row.target).endswith("SeverityTarget") else "likelihood"
        for r in risk_rows:
            entry = adjustments.setdefault(str(r.risk), {})
            levels, reasons = entry.get(target, (0, []))
            # take the max here, not the sum. two rules can hit the same
            # target on the same risk (ex:Rule_ChildrenInvolved and
            # ex:Rule_NoAlternativeChannel both escalate DigitalExclusionRisk's
            # severity) - summing 1+1 jumps two ranks, but Shape 11 checks
            # each rule independently against effRank == baseRank + ITS OWN
            # levels, so a +2 satisfies neither rule and gets flagged as
            # missing even though there's an assessment sitting right there.
            # max gives one number every applicable rule is happy with.
            entry[target] = (max(levels, int(row.levels)), reasons + [str(row.justification).strip()])



    for risk_uri, targets in adjustments.items():
        assessment = BNode()
        g.add((dep, FRIA.hasRiskAssessment, assessment))
        g.add((assessment, RDF.type, FRIA.DeploymentRiskAssessment))
        g.add((assessment, FRIA.assessesRisk, URIRef(risk_uri)))

        reasons = []
        if "severity" in targets:
            levels, why = targets["severity"]
            baseline_rows = list(_query(base, f"SELECT ?s WHERE {{ <{risk_uri}> dpv:hasSeverity ?s . }}"))



            if baseline_rows:
                baseline_uri = str(baseline_rows[0].s)
                new_uri = _escalate(_severity_scale(), baseline_uri, levels)
                g.add((assessment, FRIA.baselineSeverity, URIRef(baseline_uri)))
                g.add((assessment, FRIA.effectiveSeverity, URIRef(new_uri)))
                reasons.extend(why)
        if "likelihood" in targets:
            levels, why = targets["likelihood"]
            baseline_rows = list(_query(base, f"SELECT ?l WHERE {{ <{risk_uri}> dpv:hasLikelihood ?l . }}"))
            if baseline_rows:
                baseline_uri = str(baseline_rows[0].l)


                new_uri = _escalate(_likelihood_scale(), baseline_uri, levels)
                g.add((assessment, FRIA.baselineLikelihood, URIRef(baseline_uri)))
                g.add((assessment, FRIA.effectiveLikelihood, URIRef(new_uri)))
                reasons.extend(why)

        if reasons:
            g.add((assessment, FRIA.severityAdjustmentReason, Literal(" ".join(dict.fromkeys(reasons)))))


def build_deployment_graph(deployment_uri, model_uri, form):
    """Turns the wizard's `form` dict (org_name, oversight_level, etc.,
    collected page by page in app.py) into RDF triples - basically an
    automatically-built version of the "Part 4: deployment scenario" block
    that's hand-written in gpt4-welfare-modelcard.ttl.

    Where the ontology wants a controlled-vocabulary value (Section 7) we
    look up the real IRI via the *_IRI dicts up top rather than storing the
    raw code - "humanInTheLoop" becomes fria:HumanInTheLoopOversight - so
    the generated graph passes the same SHACL shapes as the hand-written
    examples.
    """

    from rdflib.namespace import DCTERMS, RDFS

    g = Graph()
    dep = URIRef(deployment_uri)
    g.add((dep, RDF.type, FRIA.HighRiskAIDeployment))
    g.add((dep, FRIA.usesModel, URIRef(model_uri)))

    org_name = form.get("org_name", "").strip()
    if org_name:
        g.add((dep, DCTERMS.creator, Literal(org_name)))




    label = f"{org_name}: {form.get('system_name', 'AI deployment')}".strip(": ")
    g.add((dep, RDFS.label, Literal(label or "Draft FRIA deployment")))

    annex_uri = form.get("annex_category")
    if annex_uri:
        g.add((dep, FRIA.fallsUnderAnnexIII, URIRef(annex_uri)))

    g.add((dep, FRIA.requiresFRIA, Literal(True, datatype=XSD.boolean)))

    if form.get("oversight_level"):

        g.add((dep, FRIA.requiredOversightLevel, FRIA[OVERSIGHT_LEVEL_IRI[form["oversight_level"]]]))
    if form.get("is_public_authority") is not None:
        g.add((dep, FRIA.isPublicAuthorityDeployer, Literal(form["is_public_authority"] == "yes", datatype=XSD.boolean)))
    if form.get("adaptation_type"):
        g.add((dep, FRIA.deploymentAdaptationType, FRIA[ADAPTATION_TYPE_IRI[form["adaptation_type"]]]))
    if form.get("legal_basis"):
        g.add((dep, FRIA.hasLegalBasis, DPV[form["legal_basis"]]))
    if form.get("is_ai_necessary") is not None:
        g.add((dep, FRIA.isAINecessary, Literal(form["is_ai_necessary"] == "yes", datatype=XSD.boolean)))

    contact_name = form.get("contact_name", "").strip()
    if contact_name:
        contact = BNode()


        g.add((dep, FRIA.hasResponsibleContact, contact))
        g.add((contact, RDF.type, VCARD.Individual))
        g.add((contact, VCARD.fn, Literal(contact_name)))
        if form.get("contact_role", "").strip():
            g.add((contact, VCARD.title, Literal(form["contact_role"].strip())))
        if form.get("contact_email", "").strip():
            g.add((contact, VCARD.hasEmail, URIRef(f"mailto:{form['contact_email'].strip()}")))

    if form.get("supports_decision"):
        g.add((dep, FRIA.supportsDecision, Literal(form["supports_decision"])))
    if form.get("deployment_start_date"):


        try:
            g.add((dep, FRIA.deploymentStartDate, Literal(form["deployment_start_date"], datatype=XSD.date)))
        except Exception:
            pass
    if form.get("deployment_end_date"):
        try:
            g.add((dep, FRIA.deploymentEndDate, Literal(form["deployment_end_date"], datatype=XSD.date)))
        except Exception:
            pass
    if form.get("deployment_frequency"):
        g.add((dep, FRIA.deploymentFrequency, FRIA[FREQUENCY_IRI[form["deployment_frequency"]]]))

    if form.get("can_trigger_legal_consequences") is not None:
        g.add((dep, FRIA.canTriggerLegalConsequences, Literal(form["can_trigger_legal_consequences"] == "yes", datatype=XSD.boolean)))
    if form.get("decision_stage"):
        g.add((dep, FRIA.decisionStage, FRIA[DECISION_STAGE_IRI[form["decision_stage"]]]))

    for key, prop in [
        ("children_involved", FRIA.childrenInvolved),
        ("ai_disclosure", FRIA.hasAIDisclosureToAffectedPersons),
        ("non_ai_alternative", FRIA.hasNonAIAlternative),
        ("appeal_mechanism", FRIA.hasAppealMechanism),
        ("staff_training", FRIA.staffTrainingConducted),
        ("individual_explanation", FRIA.hasIndividualExplanationMechanism),
        ("withdrawal_procedure", FRIA.hasWithdrawalProcedure),
        ("systemic_monitoring", FRIA.hasSystemicEffectMonitoring),



    ]:
        if form.get(key) is not None:
            g.add((dep, prop, Literal(form[key] == "yes", datatype=XSD.boolean)))

    if form.get("next_review_date"):
        try:
            g.add((dep, FRIA.nextReviewDate, Literal(form["next_review_date"], datatype=XSD.date)))
        except Exception:
            pass




    apply_severity_escalation_rules(g, dep, model_uri, form)

    return g


def run_compliance_check(deployment_graph, model_uri):
    """SHACL check (fria-validation-shapes.ttl) against ontology + model
    cards + this one deployment, combined. Same as validate_fria.py, just
    pointed at whatever the deployer is currently drafting instead of the
    fixed GPT-4 example. Returns the dict the compliance page reads to
    show its ticks and warnings.
    """

    data_graph = Graph()
    for t in load_base_graph():
        data_graph.add(t)
    for t in deployment_graph:
        data_graph.add(t)

    # building the graph with .add() instead of .parse() doesn't carry over
    # @prefix bindings. doesn't matter for most shapes since they resolve
    # sh:path against already-parsed URIs, but Section 8's sh:sparql
    # constraints break without this: pyshacl resolves a SPARQLConstraint's
    # prefixed names against the DATA graph, not the shapes graph, so an



    # unbound data_graph throws "Unknown namespace prefix" the moment one runs
    data_graph.bind("fria", FRIA)
    data_graph.bind("dpv", DPV)
    data_graph.bind("rdf", RDF)

    _, results_graph, _ = shacl_validate(
        data_graph,
        shacl_graph=load_shapes_graph(),
        inference="rdfs",
        abort_on_first=False,
        meta_shacl=False,
        debug=False,
    )

    # the base graph also has the OTHER model cards' example deployments and


    # risks loaded in (pick GPT-4, Mistral's data is still sitting there
    # too), so without filtering their pre-existing SHACL results would show
    # up as if they belonged to the deployer's own draft - and there's
    # nothing they can do to "fix" someone else's model card. only keep
    # results whose focus node is the model being assessed, one of its own
    # risks, or the draft deployment itself.
    deployment_uri = next(deployment_graph.subjects(RDF.type, FRIA.HighRiskAIDeployment), None)
    relevant_nodes = {model_uri}
    if deployment_uri is not None:
        relevant_nodes.add(str(deployment_uri))
    relevant_nodes |= {str(r) for r in data_graph.objects(URIRef(model_uri), FRIA.hasFundamentalRightsRisk)}

    violations, warnings = [], []
    for result in results_graph.subjects(RDF.type, SH.ValidationResult):
        focus = results_graph.value(result, SH.focusNode)



        if focus is None or str(focus) not in relevant_nodes:
            continue
        severity = results_graph.value(result, SH.resultSeverity)
        message = results_graph.value(result, SH.resultMessage)
        path = results_graph.value(result, SH.resultPath)
        entry = {
            "severity": str(severity).rsplit("#", 1)[-1] if severity else "Unknown",
            "message": str(message) if message else "",
            "path": humanize(path) if path else "Unknown property",
            "focus": humanize(focus) if focus else "Unknown",
        }

        (violations if "Violation" in entry["severity"] else warnings).append(entry)

    return {
        # not pyshacl's own "conforms" flag - that goes false on any result
        # at all, Warnings included, which would make the "all mandatory
        # fields documented" banner contradict a violations count of 0.
        # here conforms just means no Violation-severity result outstanding.
        "conforms": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,


        "triple_count": len(data_graph),
    }


def get_deployment_risk_escalations(deployment_graph):
    """Reads back the fria:DeploymentRiskAssessment individuals that
    apply_severity_escalation_rules added to this (in-memory, not saved
    anywhere) deployment graph, with each risk's label pulled from the base
    graph - what the review/document pages use for baseline-vs-effective."""
    base = load_base_graph()
    escalations = []
    for assessment in deployment_graph.objects(None, FRIA.hasRiskAssessment):
        risk = deployment_graph.value(assessment, FRIA.assessesRisk)
        if risk is None:



            continue
        label = base.value(risk, RDFS.label) or humanize(risk)
        escalations.append({
            "risk_uri": str(risk),
            "risk_label": str(label),
            "baseline_severity": humanize(deployment_graph.value(assessment, FRIA.baselineSeverity)),
            "effective_severity": humanize(deployment_graph.value(assessment, FRIA.effectiveSeverity)),
            "baseline_likelihood": humanize(deployment_graph.value(assessment, FRIA.baselineLikelihood)),
            "effective_likelihood": humanize(deployment_graph.value(assessment, FRIA.effectiveLikelihood)),
            "reason": str(deployment_graph.value(assessment, FRIA.severityAdjustmentReason) or ""),
        })


    return escalations
