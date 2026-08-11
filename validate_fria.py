"""
FRIA SHACL Validation Runner

Runs the SHACL shapes against the GPT-4 model card data and prints a
compliance report. This is the practical bit of the dissertation - proof
that a model card can be checked for FRIA completeness automatically
rather than by someone manually ticking boxes against Article 27.

The actual rules live in fria-validation-shapes.ttl, not here - this file
is just the plumbing that runs them and prints something readable.

Usage:
    python validate_fria.py

Requirements:
    pip install pyshacl rdflib
"""



import sys
from pathlib import Path
from pyshacl import validate          # the library that actually runs SHACL checks
from rdflib import Graph, Namespace, RDF, RDFS
from rdflib.namespace import DCTERMS

# File paths (relative to the project root)
BASE_DIR = Path(__file__).parent
DATA_FILE  = BASE_DIR / "gpt4-welfare-modelcard.ttl"
SHAPES_FILE = BASE_DIR / "fria-validation-shapes.ttl"
ONTOLOGY_FILE = BASE_DIR / "llm-fria-ontology-fixed.ttl"





def run_fria_validation():
    """Runs the SHACL check and prints a FRIA compliance report. Returns
    True if fully compliant, False otherwise."""

    print("LLM-FRIA Compliance Checker")
    print("Article 27 EU AI Act FRIA Readiness Validation")
    print()

    print("Loading data graph...")
    data_graph = Graph()

    data_graph.parse(str(DATA_FILE), format="turtle")

    # need the ontology in here too, otherwise the checker has no idea what
    # fria:HighRiskAIDeployment even means - it's just a word to it
    data_graph.parse(str(ONTOLOGY_FILE), format="turtle")

    print(f"  Data graph loaded: {len(data_graph)} triples")
    print()

    print("Loading SHACL shapes graph...")
    shapes_graph = Graph()
    shapes_graph.parse(str(SHAPES_FILE), format="turtle")
    print(f"  Shapes graph loaded: {len(shapes_graph)} triples")
    print()



    print("Running SHACL validation...")

    # inference="rdfs" so subclass reasoning applies first - a risk whose
    # type is a subclass of FundamentalRightsRisk still gets treated as one
    conforms, results_graph, results_text = validate(
        data_graph,
        shacl_graph=shapes_graph,
        inference="rdfs",
        abort_on_first=False,
        meta_shacl=False,


        debug=False
    )

    # results_graph is RDF too - unpack it into plain dicts so it's printable
    SH = Namespace("http://www.w3.org/ns/shacl#")

    violations = []
    warnings = []

    for result in results_graph.subjects(RDF.type, SH.ValidationResult):
        severity = results_graph.value(result, SH.resultSeverity)
        message  = results_graph.value(result, SH.resultMessage)
        path     = results_graph.value(result, SH.resultPath)
        focus    = results_graph.value(result, SH.focusNode)


        entry = {
            "severity": str(severity).split("#")[-1] if severity else "Unknown",
            "message":  str(message) if message else "No message",
            "path":     str(path).split("#")[-1] if path else "Unknown property",
            "focus":    str(focus).split("/")[-1] if focus else "Unknown node"
        }

        # Violation = hard requirement missing, anything else is just a
        # recommendation
        if "Violation" in entry["severity"]:
            violations.append(entry)
        else:


            warnings.append(entry)

    # not pyshacl's conforms flag - that trips on a Warning alone, which
    # would print "NON-COMPLIANT" next to "0 VIOLATIONS found"
    conforms = len(violations) == 0

    if conforms:
        print()
        print("  RESULT: FULLY COMPLIANT")
        print()
        print("  This model card contains all information required for an")
        print("  Article 27 FRIA. All mandatory fields are documented.")
    else:
        print()

        print("  RESULT: NON-COMPLIANT")
        print()
        print(f"  {len(violations)} VIOLATIONS found (mandatory requirements missing)")
        print(f"  {len(warnings)} WARNINGS found (recommended fields missing)")
        print()

    if violations:
        print("  VIOLATIONS (must fix before deployment):")
        for i, v in enumerate(violations, 1):
            print()
            print(f"  [{i}] Property: {v['path']}")
            print(f"      Node:     {v['focus']}")



            # Wrap long messages at 65 chars
            msg = v["message"]
            words = msg.split()
            line = "      "
            for word in words:
                if len(line) + len(word) > 70:
                    print(line)
                    line = "      " + word + " "
                else:
                    line += word + " "
            if line.strip():
                print(line)


    if warnings:
        print()
        print("  WARNINGS (recommended improves FRIA quality):")
        for i, w in enumerate(warnings, 1):
            print()
            print(f"  [{i}] Property: {w['path']}")
            msg = w["message"]
            words = msg.split()
            line = "      "
            for word in words:
                if len(line) + len(word) > 70:
                    print(line)
                    line = "      " + word + " "
                else:

                    line += word + " "
            if line.strip():
                print(line)

    print()
    print("SUMMARY")
    print(f"  Data file:    {DATA_FILE.name}")
    print(f"  Shapes file:  {SHAPES_FILE.name}")
    print(f"  Triples:      {len(data_graph)}")
    print(f"  Result:       {'COMPLIANT' if conforms else 'NON-COMPLIANT'}")
    print(f"  Violations:   {len(violations)}")
    print(f"  Warnings:     {len(warnings)}")
    print()


    return conforms


if __name__ == "__main__":
    compliant = run_fria_validation()
    sys.exit(0 if compliant else 1)
