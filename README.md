# LLM-FRIA Ontology: Setup and Run Guide

## What this is

This is the implementation behind my MSc dissertation, *"Semantic Model Card Metadata for LLM Fundamental Rights Risk Assessment under the EU AI Act."*

There are four pieces:

1. **An OWL ontology** (`llm-fria-ontology-fixed.ttl`) defining 12 LLM-specific fundamental rights risk classes, controlled vocabularies for severity, likelihood, reversibility, oversight level and the rest of the enumerated properties, plus a rule-based mechanism (Section 8) for escalating a risk's severity or likelihood per deployment context without touching the model's baseline rating.
2. **Two example model cards**: GPT-4 in a welfare-benefits deployment, and Mistral Large 2 in an asylum-triage deployment. I picked deliberately different providers, licensing models and Annex III categories so the ontology's range actually gets exercised, not just one narrow case.
3. **SHACL validation shapes** that check automatically whether a model card has everything an Article 27 FRIA needs.
4. **A web app** (the FRIA Drafting Assistant) that walks a deployer through a short wizard and produces a complete Article 27 FRIA document from their answers plus the published model card data.

`llm-fria-ontology-fixed.ttl` is the one every script and the app actually load. `llm-fria-ontology.ttl` is an earlier draft I kept around for reference; nothing in this project reads it anymore.

---

## Glossary, if any of this is new to you

Not everyone marking or reading this will have a semantic-web or EU-AI-law background, so here's the short version of the vocabulary the code comments and this README assume. Skip it if RDF/OWL/SHACL and the AI Act are already familiar.

**Semantic web basics**

RDF states facts as "subject – predicate – object", a **triple**, so "GPT-4 has-risk Hallucination Risk" is one. A `.ttl` (Turtle) file is just a pile of these in a compact syntax. Everything gets a full **URI** as its ID, which gets unwieldy to type out every time, hence the **prefix** shorthand: `fria:` stands in for `https://w3id.org/llm-fria#`, so `fria:HallucinationRisk` is really that full address underneath.

`llm-fria-ontology-fixed.ttl` is the **ontology**: it defines what kinds of things exist (**classes**) and how they relate (**properties**). `fria:HallucinationRisk` is a class; an **individual** is one specific instance of it, so `ex:GPT4_Risk_Hallucination` is GPT-4's own hallucination risk, with its own severity and evidence attached. Properties are either **object properties**, pointing at another thing (`fria:hasFundamentalRightsRisk` goes from a model to a risk), or **datatype properties**, holding plain data like a date or boolean. `rdfs:label`/`rdfs:comment` are just a name and a longer description hung off a URI - what Protégé actually displays instead of the raw address. `rdfs:subClassOf` means "is a more specific kind of" (`fria:BiasRisk rdfs:subClassOf fria:FundamentalRightsRisk` - every bias risk counts as a fundamental rights risk too).

SHACL is the part that checks a graph has everything it's supposed to (a shape says "every X needs at least one Y" - a form validator, for graphs). SPARQL is just the query language for asking a graph questions, SQL's rough equivalent.

Worth explaining why the ontology reuses DPV and the AI Act's own vocabulary rather than inventing terms for "risk" or "severity" - so that anything already speaking DPV can read this data too, instead of one more private vocabulary nobody outside the project understands. Standard move in ontology work, not something I came up with.

**Legal basics**

The **EU AI Act** (Regulation (EU) 2024/1689) sorts systems into risk tiers. Anything used in an **Annex III** context - the Act's list of high-stakes areas: employment, education, essential services, law enforcement, migration/asylum, justice - is automatically **high-risk**, no separate test needed. Each numbered entry on that list is an **Annex III category**, and the ontology's `fria:AnnexIII_*` terms just mirror it.

**Deployer** vs **provider** comes up constantly: the deployer actually runs the system (a city council running an eligibility tool), the provider built the underlying model (OpenAI, Mistral AI). **Article 27** is the obligation this whole project is built around - before switching on a high-risk system, certain deployers have to document what it's for, who it affects, what rights risks it carries, and what safeguards exist. That document is the **Fundamental Rights Impact Assessment (FRIA)**; automating its production is the point of this project.

Every risk in the ontology links back to one or more articles of the **EU Charter of Fundamental Rights** - non-discrimination (Art. 21), good administration (Art. 41) and effective remedy (Art. 47) come up most. **GPAI** just means general-purpose models like GPT-4 or Mistral Large 2; the Act has separate transparency rules for their providers (Art. 53, Annex XI-XII), which is why the ontology also tracks provider-side facts like hallucination rate. **GDPR** only shows up for the legal-basis field - e.g. Art. 6(1)(e), performance of a public-interest task.

---

## Project layout

Everything sits flat in this one folder, with no subdirectories.

```
llm-fria-ontology-fixed.ttl       the ontology, canonical, use this one
llm-fria-ontology.ttl             superseded draft, not loaded by anything

gpt4-welfare-modelcard.ttl        example model card: GPT-4 in a welfare deployment
mistral-asylum-modelcard.ttl      example model card: Mistral Large 2 in an asylum deployment

fria-validation-shapes.ttl        SHACL compliance rules
fria-competency-queries.sparql    11 competency queries (for Apache Jena Fuseki)

validate_fria.py                  runs the SHACL check against the GPT-4 model card
run_sparql_queries.py             runs 8 of the competency queries against the GPT-4 model card

fria_engine.py                    ontology/SHACL/SPARQL logic behind the web app
app.py                            the Flask app (FRIA Drafting Assistant)
templates/                        HTML templates
static/style.css                  stylesheet

requirements.txt
README.md
```

---

## Step 1: Python

You need 3.10 or later.

```bash
python3 --version
```

Grab it from https://www.python.org/downloads/ if you don't have it.

---

## Step 2: dependencies

From this folder:

```bash
pip install -r requirements.txt
```

That pulls in **rdflib** (reads/writes RDF and Turtle), **pyshacl** (runs the SHACL checks) and **flask** (the web app).

---

## Step 3: run the SHACL validation

This is the core demo: it checks whether the GPT-4 model card has everything Article 27 requires.

```bash
python validate_fria.py
```

Expected output looks roughly like:

```
LLM-FRIA Compliance Checker
Article 27 EU AI Act FRIA Readiness Validation

Loading data graph...
  Data graph loaded: 1807 triples

Loading SHACL shapes graph...
  Shapes graph loaded: 209 triples

Running SHACL validation...

  RESULT: FULLY COMPLIANT

  This model card contains all information required for an
  Article 27 FRIA. All mandatory fields are documented.

SUMMARY
  Data file:    gpt4-welfare-modelcard.ttl
  Shapes file:  fria-validation-shapes.ttl
  Triples:      1807
  Result:       COMPLIANT
  Violations:   0
  Warnings:     0
```

**To see a non-compliant result:** open `gpt4-welfare-modelcard.ttl`, find a risk (e.g. `ex:GPT4_Risk_Bias`), and delete or comment out its `dpv:hasSeverity` line. Re-run the validator and you'll get a violation with a message explaining exactly which Article 27 requirement broke and why. That's the SHACL checker acting as an automatic compliance inspector. Put the line back when you're done poking at it.

---

## Step 4: run the web app

The deployer-facing side, built on the ontology, the SHACL shapes and the model cards. A government body answers a short guided wizard about its deployment, and the app generates a full Article 27 FRIA document from the answers plus the published model card data.

```bash
python app.py
```

Open http://127.0.0.1:5000, click **Start a new FRIA draft**, and the wizard will:

1. Ask which AI model you're deploying (currently GPT-4 or Mistral Large 2), read straight from `gpt4-welfare-modelcard.ttl` and `mistral-asylum-modelcard.ttl`.
2. Ask for your organisation, legal basis and Annex III category.
3. Ask about the decision process, who's affected, and what oversight is in place.
4. Run the same SHACL check as Step 3, against your combined answers.
5. Generate the document, with a Save-as-PDF button.

To add another model, publish a new `.ttl` model card (either existing one works as a template) and add its path to `MODEL_CARD_FILES` in `fria_engine.py`.

---

## Step 5: run the SPARQL queries

This shows that a civil servant's system could pull FRIA-relevant facts out of a model card automatically, without anyone reading it by hand.

```bash
python run_sparql_queries.py
```

Eight result tables come back, covering: every fundamental rights risk with severity/likelihood/reversibility, mitigation measures per risk, affected groups ranked by risk count, which Charter rights get threatened most often, irreversible high-severity risks, the deployment overview, permitted/prohibited Annex III uses, and which risks got escalated for the deployment (Section 8) and why.

---

## Step 6: open it in Protégé (optional)

Protégé is a free ontology editor and a good way to browse the class hierarchy and run a reasoner.

1. Download it from https://protege.stanford.edu/
2. File → Open → `llm-fria-ontology-fixed.ttl`
3. Reasoner menu → select HermiT
4. Reasoner → Start reasoner
5. No errors means the ontology is logically consistent.
6. The Classes tab shows the risk hierarchy and the Section 7 controlled-vocabulary schemes.

---

## Step 7: load it into Apache Jena Fuseki (full SPARQL demo)

For all 11 reference competency queries against a real triple store:

1. Download Fuseki from https://jena.apache.org/download/
2. Unzip, then run `./fuseki-server --update --mem /fria`
3. Open http://localhost:3030
4. "Add data" → upload `llm-fria-ontology-fixed.ttl` and `gpt4-welfare-modelcard.ttl`
5. Go to the query panel
6. Paste queries in from `fria-competency-queries.sparql`
7. Run each one and look at what comes back

Queries that join on `rdfs:label` for `risk:` (DPV) or `eu-rights:` URIs will only resolve to readable labels if you also load the real DPV and EU-Rights vocabulary files; those aren't bundled here. Without them the queries still return rows, just with raw URIs instead of labels.

---

## What each file actually does

### `llm-fria-ontology-fixed.ttl`

The vocabulary file: the dictionary. Defines `fria:LargeLanguageModel`; the 12 risk classes (`fria:HallucinationRisk`, `fria:BiasRisk`, etc.); the properties linking models to risks, risks to mitigations, and risks to Charter rights; the Section 7 controlled-vocabulary schemes (severity-style enumerations for reversibility, oversight level, impact scale/duration/directness/intentionality, hallucination rate, explainability, overconfidence, adaptation type, frequency, decision stage); interoperability links from DPV's fine-grained Annex III sub-point classes up to this ontology's broader categories; and Section 8, the deployment-specific risk assessment mechanism. `fria:DeploymentRiskAssessment` re-scores one of a model's risks for a given deployment (children involved, output can trigger legal consequences, etc.) without ever touching the risk's own baseline. The rules driving that (`fria:SeverityEscalationRule`) live as RDF individuals, not Python; see `apply_severity_escalation_rules` in `fria_engine.py`.

### `gpt4-welfare-modelcard.ttl` / `mistral-asylum-modelcard.ttl`

The filled-in examples: the data. Each has an LLM as a `fria:LargeLanguageModel`, all 12 risks fully documented (including a `risk:RiskSource` reused from DPV's own risk module and a `dpv:hasConsequence`/`dpv:hasImpact` pair per risk), a fictional high-risk deployment (Dublin City Council for GPT-4, a Berlin immigration office for Mistral), the mitigation measures, and seven `fria:DeploymentRiskAssessment` individuals per deployment showing the Section 8 escalation rules in practice. The two cards are deliberately different (closed-weight/US/welfare versus open-weight/EU/asylum), so the same risk classes end up with different severity, likelihood and risk-source assessments depending on model and context. See the comment block at the top of `mistral-asylum-modelcard.ttl` for the reasoning behind each difference.

### `fria-validation-shapes.ttl`

The compliance checker. Each rule maps to a specific Article 27 requirement or AI Act obligation, and reading a model card against these tells you exactly what's still missing.

### `fria-competency-queries.sparql`

11 questions a civil servant would actually need answered for their FRIA: what a real deployer's system would run to auto-populate sections of the form.

### `fria_engine.py` / `app.py`

The web app. `fria_engine.py` holds all the ontology/SHACL/SPARQL logic and has no Flask code in it; `app.py` is the wizard that collects answers, builds an RDF graph for that specific deployment, runs the SHACL check, and renders the document.

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'pyshacl'` (or `'flask'`)**: run `pip install -r requirements.txt`.

**`FileNotFoundError`**: run the scripts from inside this folder. All paths are relative to it, and there's nothing to `cd` into since it's flat.

**Syntax error in a Turtle file**: Turtle is picky about punctuation. Every statement ends in a period; every property in a list uses a semicolon except the last, which uses a period. Check that first.

**Protégé shows errors**: the ontology references DPV and EU-Rights URIs, which are external vocabularies Protégé won't always resolve on its own. That's expected; the ontology itself is still valid, and the classes/properties actually defined here still display fine.

**A SPARQL query returns fewer columns than expected, or a URI instead of a label**: same cause as the Fuseki note above. The DPV/EU-Rights vocabularies aren't bundled as local files, so their `rdfs:label`s only resolve if you load the real vocabulary files too. Anything under the `fria:` prefix always resolves locally, since it's defined right here in `llm-fria-ontology-fixed.ttl`.
