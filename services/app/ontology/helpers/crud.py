from typing import Any, Dict, Optional, Tuple, List
import requests
from rdflib import ConjunctiveGraph, Graph, URIRef
from urllib.parse import quote
from app.config import Config
from app.ontology.helpers.extract import mime_for

# Push the ontology graph to a Fuseki triplestore
def push_to_fuseki(
    ontology_graph: Graph,
    ontology_format: str,
    graph_uri: Optional[str],
    replace: bool,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Push the ontology into Fuseki using the Graph Store Protocol.
    If graph_uri is None, writes to the default graph.
    """
    base = Config.FUSEKI_BASE_URL or "http://host.docker.internal:3030"
    dataset = Config.FUSEKI_DATASET
    user = Config.FUSEKI_USER
    pwd = Config.FUSEKI_PWD

    fmt = (ontology_format or "turtle").lower()
    payload = ontology_graph.serialize(format=fmt)
    if isinstance(payload, str):
        payload = payload.encode("utf-8")

    content_type = mime_for(fmt)
    auth = (user, pwd) if user and pwd else None

    gsp = "{}/{}/data".format(base.rstrip("/"), dataset)
    if graph_uri:
        url = "{}?graph={}".format(gsp, quote(graph_uri, safe=""))
        graph_label = graph_uri
    else:
        url = "{}?default".format(gsp)
        graph_label = "default"

    method = requests.put if replace else requests.post
    try:
        r = method(url, data=payload, headers={"Content-Type": content_type}, auth=auth, timeout=20)
        ok = 200 <= r.status_code < 300
        return ok, {
            # "endpoint": url,
            "method": "PUT" if replace else "POST",
            "status": r.status_code,
            "reason": r.reason,
            "bytes_sent": len(payload),
            "content_type": content_type,
            "graph": graph_label,
        }
    except Exception as e:
        return False, {
            # "endpoint": url,
            "method": "PUT" if replace else "POST",
            "error": str(e),
            "graph": graph_label,
        }

def list_named_graphs(jsonld_text: str) -> List[Tuple[str, int]]:
    cg = ConjunctiveGraph()
    cg.parse(data=jsonld_text, format="json-ld")
    out: List[Tuple[str, int]] = []
    for ctx in cg.contexts():
        if isinstance(ctx.identifier, URIRef):
            out.append((str(ctx.identifier), len(ctx)))
    return sorted(out, key=lambda x: x[0])

def _nt_for_context(ctx) -> str:
    g = Graph()
    for t in ctx.triples((None, None, None)):
        g.add(t)
    nt = g.serialize(format="nt")
    return nt.decode("utf-8") if isinstance(nt, bytes) else nt

def upsert_np_graphs_strict_transaction(
    jsonld_text: str,
    only_these_suffixes: Optional[List[str]] = None,  # e.g. ["#assertion", "#provenance", "#pubinfo", "#head"]
    timeout: int = 120,
    append_only: bool = False,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Build ONE SPARQL Update that clears and inserts all graphs in the nanopublication.
    Runs as a single transactional operation in Fuseki.
    When append_only=True, skips the CLEAR step so new triples are added to existing graphs.
    Returns (ok, report).
    """
    base = Config.FUSEKI_BASE_URL or "http://host.docker.internal:3032"
    dataset = Config.FUSEKI_DATASET
    user = Config.FUSEKI_USER
    pwd = Config.FUSEKI_PWD
    auth = (user, pwd) if user and pwd else None

    cg = ConjunctiveGraph()
    cg.parse(data=jsonld_text, format="json-ld")

    def _wanted(uri: str) -> bool:
        if not only_these_suffixes:
            return True
        return any(uri.endswith(suf) for suf in only_these_suffixes)

    # Build a single SPARQL UPDATE text
    updates = []
    graphs_summary: Dict[str, Any] = {}
    for ctx in cg.contexts():
        if not isinstance(ctx.identifier, URIRef):
            continue
        graph_uri = str(ctx.identifier)
        if not _wanted(graph_uri):
            continue

        nt = _nt_for_context(ctx).strip()
        if nt:
            if append_only:
                updates.append(f"INSERT DATA {{ GRAPH <{graph_uri}> {{\n{nt}\n}} }}")
            else:
                updates.append(f"CLEAR SILENT GRAPH <{graph_uri}> ; INSERT DATA {{ GRAPH <{graph_uri}> {{\n{nt}\n}} }}")
        else:
            if not append_only:
                updates.append(f"CLEAR SILENT GRAPH <{graph_uri}>")
        graphs_summary[graph_uri] = {"triples": nt.count("\n")}

    if not updates:
        return False, {"message": "No named graphs found in JSON-LD to persist."}

    update_body = ";\n".join(updates) + "\n"

    endpoint = f"{base}/{dataset}/update"
    headers = {"Content-Type": "application/sparql-update; charset=utf-8"}

    try:
        r = requests.post(endpoint, data=update_body.encode("utf-8"), headers=headers, auth=auth, timeout=timeout)
        ok = 200 <= r.status_code < 300
        report = {
            "status": r.status_code,
            "ok": ok,
            "graphs": graphs_summary,
            "bytes_sent": len(update_body.encode("utf-8")),
            "endpoint": endpoint,
            "error": None if ok else r.text,
        }
        return ok, report
    except Exception as e:
        return False, {
            "status": 0,
            "ok": False,
            "graphs": graphs_summary,
            "endpoint": endpoint,
            "error": str(e),
        }


def _stage_failure(stage: str, status: int, error: str):
    """(False, report) for a delete that failed at the given stage."""
    return False, {
        "ok": False,
        "stage": stage,
        "status": status,
        "graphs_deleted": [],
        "error": error,
    }


def delete_np_graphs(
    entity_uri: str,
    timeout: int = 120,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Delete all nanopub named graphs for entity_uri.
    Our nanopub graphs follow a known pattern (#head, #assertion, #provenance, #pubinfo),
    so we ask which of those four exist and clear only those.
    Returns (ok, report).
    """
    base = Config.FUSEKI_BASE_URL or "http://host.docker.internal:3032"
    dataset = Config.FUSEKI_DATASET
    user = Config.FUSEKI_USER
    pwd = Config.FUSEKI_PWD
    auth = (user, pwd) if user and pwd else None

    query_endpoint = f"{base}/{dataset}/query"
    update_endpoint = f"{base}/{dataset}/update"

    NP_SUFFIXES = ["#head", "#assertion", "#provenance", "#pubinfo"]
    graph_uris = [f"{entity_uri}{s}" for s in NP_SUFFIXES]

    # Ask only about the four known graphs, never list every named graph.
    values = " ".join(f"<{g}>" for g in graph_uris)
    # FILTER EXISTS stops at a graph's first triple instead of reading them all.
    discovery = (
        f"SELECT ?g WHERE {{ VALUES ?g {{ {values} }} "
        f"FILTER EXISTS {{ GRAPH ?g {{ ?s ?p ?o }} }} }}"
    )
    try:
        r = requests.post(
            query_endpoint,
            data={"query": discovery},
            headers={"Accept": "application/sparql-results+json"},
            auth=auth,
            timeout=timeout,
        )
        if not 200 <= r.status_code < 300:
            return _stage_failure("discovery", r.status_code, r.text)
        found = {
            b["g"]["value"] for b in r.json()["results"]["bindings"]
        }
    except Exception as e:
        return _stage_failure("discovery", 0, str(e))
    graph_uris = [g for g in graph_uris if g in found]
    if not graph_uris:
        return True, {
            "ok": True,
            "status": r.status_code,
            "graphs_deleted": [],
            "error": None,
        }

    clears = [f"CLEAR SILENT GRAPH <{g}>" for g in graph_uris]
    update_body = ";\n".join(clears) + "\n"

    try:
        r = requests.post(
            update_endpoint,
            data=update_body.encode("utf-8"),
            headers={"Content-Type": "application/sparql-update; charset=utf-8"},
            auth=auth,
            timeout=timeout,
        )
        if not 200 <= r.status_code < 300:
            return _stage_failure("update", r.status_code, r.text)
        return True, {
            "ok": True,
            "status": r.status_code,
            "graphs_deleted": graph_uris,
            "error": None,
        }
    except Exception as e:
        return _stage_failure("update", 0, str(e))