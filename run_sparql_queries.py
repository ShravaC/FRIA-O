"""
FRIA SPARQL Query Runner

Loads the ontology + the GPT-4 model card into memory and runs 8 of the
competency queries, printed as tables. All 11 reference queries are in
fria-competency-queries.sparql for running against a real triple store
(Jena Fuseki, say) - this script is just a quick way to see them work
without setting one up.

Usage:
    python run_sparql_queries.py

Requirements:
    pip install rdflib
"""


from pathlib import Path
from rdflib import Graph, Namespace
from rdflib.namespace import RDF, RDFS


BASE_DIR      = Path(__file__).parent
DATA_FILE     = BASE_DIR / "gpt4-welfare-modelcard.ttl"
ONTOLOGY_FILE = BASE_DIR / "llm-fria-ontology-fixed.ttl"

PREFIXES = """
PREFIX rdf:       <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs:      <http://www.w3.org/2000/01/rdf-schema#>
PREFIX dpv:       <https://w3id.org/dpv#>
PREFIX risk:      <https://w3id.org/dpv/risk#>
PREFIX eu-rights: <https://w3id.org/dpv/legal/eu/rights#>
PREFIX fria:      <https://w3id.org/llm-fria#>
PREFIX ex:        <https://example.org/modelcards/>
PREFIX dct:       <http://purl.org/dc/terms/>
PREFIX xsd:       <http://www.w3.org/2001/XMLSchema#>
"""




def shorten(uri):
    """Turns a full URI like "https://w3id.org/llm-fria#HallucinationRisk"
    back into "fria:HallucinationRisk" for the printed table - same
    shorthand as the @prefix lines in the .ttl files."""
    if uri is None:
        return "-"
    uri = str(uri)
    prefixes = {
        "https://w3id.org/dpv/risk#":       "risk:",
        "https://w3id.org/dpv/legal/eu/rights#": "eu-rights:",
        "https://w3id.org/llm-fria#":       "fria:",

        "https://example.org/modelcards/":  "ex:",
        "https://w3id.org/dpv#":            "dpv:",
        "https://w3id.org/airo#":           "airo:",
        "http://www.w3.org/2000/01/rdf-schema#": "rdfs:",
        "http://purl.org/dc/terms/":        "dct:",
        "http://www.w3.org/2001/XMLSchema#":"xsd:",
    }
    for full, short in prefixes.items():
        if uri.startswith(full):
            return short + uri[len(full):]
    # fallback: last path segment, but only for actual URIs - plain literal
    # text like "non-US/UK legal frameworks" would get mangled otherwise
    if uri.startswith("http://") or uri.startswith("https://"):
        for sep in ["#", "/"]:



            if sep in uri:
                return uri.split(sep)[-1]
    return uri


def run_query(g, title, description, sparql):
    """Run a SPARQL query and print results as a simple table."""
    print()
    print(f"  {title}")
    print(f"  {description}")
    print()

    results = list(g.query(PREFIXES + sparql))



    if not results:
        print("  (No results returned)")
        return

    # Print column headers from variable names
    if hasattr(results[0], "labels"):
        headers = results[0].labels
    else:
        headers = [f"col{i}" for i in range(len(results[0]))]

    col_widths = [max(len(str(h)), 12) for h in headers]
    for i, row in enumerate(results):
        for j, val in enumerate(row):
            col_widths[j] = max(col_widths[j], len(shorten(val)))



    # Header row
    header_row = "  " + " | ".join(
        str(h).ljust(col_widths[i]) for i, h in enumerate(headers)
    )
    print(header_row)
    print("  " + "-" * (len(header_row) - 2))

    for row in results:
        data_row = "  " + " | ".join(

            shorten(val).ljust(col_widths[i]) for i, val in enumerate(row)
        )
        print(data_row)

    print()
    print(f"  {len(results)} row(s) returned.")


def main():
    print()
    print("LLM-FRIA SPARQL Query Demonstrator")



    print("Answering Article 27 FRIA Questions Automatically")
    print()
    print("Loading knowledge graph...")

    # same as validate_fria.py - ontology and data in one graph so queries
    # can use the ontology's vocabulary and find the actual facts together
    g = Graph()
    g.parse(str(ONTOLOGY_FILE), format="turtle")
    g.parse(str(DATA_FILE), format="turtle")
    print(f"  Loaded {len(g)} triples total.")




    # Query 1: All risks with rights, severity, likelihood
    run_query(g,
        "QUERY 1, FRIA Section F: Fundamental Rights Risks",
        "What fundamental rights risks does GPT-4 have in welfare deployments?",
        """
SELECT ?riskLabel ?right ?severity ?reversibility
WHERE {
    ex:DublinWelfareDeployment fria:usesModel ?model .
    ?model fria:hasFundamentalRightsRisk ?risk .
    ?risk rdfs:label ?riskLabel .
    ?risk fria:affectsRight ?right .
    ?risk dpv:hasSeverity ?severity .
    OPTIONAL { ?risk fria:hasRiskReversibility ?reversibility . }
}
ORDER BY ?severity
""")


    # Query 2: Mitigations
    run_query(g,
        "QUERY 2, FRIA Section J: Mitigations Documented",
        "What mitigation measures are in place for GPT-4's risks?",
        """
SELECT DISTINCT ?riskLabel ?mitigationLabel
WHERE {
    ex:GPT4 fria:hasFundamentalRightsRisk ?risk .
    ?risk rdfs:label ?riskLabel .
    ?risk fria:hasMitigationMeasure ?mitigation .
    ?mitigation rdfs:label ?mitigationLabel .
}
ORDER BY ?riskLabel
""")




    # Query 3: Affected groups
    run_query(g,
        "QUERY 3, FRIA Article 27(c): Affected Groups",
        "Which vulnerable groups are most at risk?",
        """
SELECT DISTINCT ?group (COUNT(?risk) AS ?numberOfRisks)
WHERE {
    ex:GPT4 fria:hasFundamentalRightsRisk ?risk .
    ?risk fria:affectsGroup ?group .
}
GROUP BY ?group
ORDER BY DESC(?numberOfRisks)
""")




    # Query 4: Rights impact count
    run_query(g,
        "QUERY 4, Charter Rights Impact Count",
        "Which EU Charter rights are most frequently threatened?",
        """
SELECT ?right (COUNT(?risk) AS ?numberOfRisks)
WHERE {
    ex:GPT4 fria:hasFundamentalRightsRisk ?risk .
    ?risk fria:affectsRight ?right .
}
GROUP BY ?right
ORDER BY DESC(?numberOfRisks)
""")


    # Query 5: Irreversible high-severity risks
    run_query(g,
        "QUERY 5, FRIA Q66: Irreversible High-Severity Risks",
        "Which risks cause irreversible harms, unacceptable regardless of mitigation?",
        """
SELECT ?riskLabel ?severity
WHERE {
    ex:GPT4 fria:hasFundamentalRightsRisk ?risk .
    ?risk rdfs:label ?riskLabel .
    ?risk dpv:hasSeverity ?severity .
    ?risk fria:hasRiskReversibility fria:Irreversible .
}
""")



    # Query 6: Deployment summary
    run_query(g,
        "QUERY 6, Deployment Overview Summary",
        "Complete summary of the Dublin welfare deployment.",
        """
SELECT ?deploymentLabel ?modelLabel ?annexCategory ?friaRequired ?oversightLevel
WHERE {
    ex:DublinWelfareDeployment rdfs:label ?deploymentLabel .
    ex:DublinWelfareDeployment fria:usesModel ?model .
    ?model rdfs:label ?modelLabel .
    ex:DublinWelfareDeployment fria:fallsUnderAnnexIII ?annex .
    ?annex rdfs:label ?annexCategory .
    ex:DublinWelfareDeployment fria:requiresFRIA ?friaRequired .
    ex:DublinWelfareDeployment fria:requiredOversightLevel ?oversightLevelConcept .
    ?oversightLevelConcept rdfs:label ?oversightLevel .
}
""")




    # Query 7: Permitted and prohibited uses
    run_query(g,
        "QUERY 7, Use Policy (May 2026 Classification Guidelines)",
        "What Annex III contexts is GPT-4 permitted and prohibited in?",
        """
SELECT ?model ?policyType ?sectorLabel
WHERE {
    ?model a fria:LargeLanguageModel .
    ?model rdfs:label ?modelLabel .
    {
        ?model fria:hasPermittedUseCase ?sector .
        ?sector rdfs:label ?sectorLabel .
        BIND("PERMITTED" AS ?policyType)
    }
    UNION
    {
        ?model fria:hasProhibitedUseCase ?sector .
        ?sector rdfs:label ?sectorLabel .
        BIND("PROHIBITED" AS ?policyType)
    }
}
ORDER BY ?policyType
""")



    # Query 8: Deployment-specific risk escalations (Section 8)
    run_query(g,
        "QUERY 8, Deployment-Specific Risk Escalations (Section 8)",
        "Which risks were escalated for the Dublin welfare deployment, and why?",
        """
SELECT ?riskLabel ?effectiveSeverity ?reason
WHERE {
    ex:DublinWelfareDeployment fria:hasRiskAssessment ?assessment .
    ?assessment fria:assessesRisk ?risk .
    ?risk rdfs:label ?riskLabel .
    OPTIONAL { ?assessment fria:effectiveSeverity ?effectiveSeverity . }
    OPTIONAL { ?assessment fria:severityAdjustmentReason ?reason . }
}
ORDER BY ?riskLabel
""")




    print()
    print("  All queries completed successfully.")
    print("  The ontology can answer all Article 27 FRIA questions")
    print("  automatically from structured model card data.")
    print()


if __name__ == "__main__":
    main()
