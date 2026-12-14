"""
Route tests for DELETE /ontology/nanopub/ against an in-memory fake Fuseki.

The fake answers every HTTP call made through requests (any verb, any
session) from an rdflib Dataset, so the tests observe what the delete does
to the stored graphs rather than the text of the queries it sends. Updates
are parsed by rdflib's SPARQL 1.1 update parser; one that fails to parse is
refused with HTTP 400, as Fuseki refuses it.
"""
import datetime
import os
import sys
import unittest
from urllib.parse import parse_qs
from unittest.mock import patch

import jwt
import requests
from flask import Flask
from rdflib import Dataset, URIRef
from rdflib.namespace import RDF
from rdflib.plugins.sparql import prepareUpdate

sys.path.append(
    os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.config import Config
from app.ontology.routes import ontology

SECRET = 'test-secret'
REQ_ID = 'delete-req-id'
# Unresolvable on purpose: nothing these tests send may reach a live Fuseki.
FAKE_FUSEKI = 'http://fuseki.invalid'

NP = 'http://materialsmine.org/np/'
INFERRED = URIRef('http://materialsmine.org/inferred')
OTHER_GRAPH = URIRef('http://materialsmine.org/ontology')
SUFFIXES = ['#head', '#assertion', '#provenance', '#pubinfo']
CLASS_A = URIRef('http://materialsmine.org/ns/ClassA')
CLASS_B = URIRef('http://materialsmine.org/ns/ClassB')


def _text(value):
    if isinstance(value, bytes):
        return value.decode('utf-8')
    return value


class FakeFuseki:
    """Answers SPARQL query, update and graph-store calls from a Dataset."""

    def __init__(self):
        self.ds = Dataset()
        self.updates = []

    def seed_nanopub(self, uri):
        for suffix in SUFFIXES:
            g = self.ds.graph(URIRef(uri + suffix))
            g.add((URIRef(uri), RDF.type, URIRef(NP + 'Thing' + suffix[1:])))

    def triples_in(self, graph_uri):
        return len(self.ds.graph(URIRef(graph_uri)))

    def handle(self, session, method, url, params=None, data=None,
               headers=None, **kwargs):
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        ctype = headers.get('content-type', '').lower()
        fields = {}
        for source in (params, data):
            if isinstance(source, dict):
                fields.update({k: _text(v) for k, v in source.items()})
        body = data if not isinstance(data, dict) else None
        body = _text(body)
        if body and 'x-www-form-urlencoded' in ctype:
            fields.update({k: v[0] for k, v in parse_qs(body).items()})
            body = None
        if isinstance(params, str):
            fields.update({k: v[0] for k, v in parse_qs(params).items()})
        if '?' in url:
            url, query_string = url.split('?', 1)
            fields.update(
                {k: v[0] for k, v in parse_qs(query_string).items()})

        if 'update' in fields:
            return self._update(url, fields['update'])
        if 'query' in fields:
            return self._query(url, fields['query'], headers)
        if body and 'sparql-update' in ctype:
            return self._update(url, body)
        if body and 'sparql-query' in ctype:
            return self._query(url, body, headers)
        if url.endswith(('/update',)) and body:
            return self._update(url, body)
        if url.endswith(('/query', '/sparql')) and body:
            return self._query(url, body, headers)
        if 'graph' in fields:
            return self._graph_store(url, method, fields['graph'])
        return self._response(url, 400, 'fake Fuseki: unrecognised request')

    def _update(self, url, text):
        self.updates.append(text)
        try:
            self.ds.update(text)
        except Exception as e:
            return self._response(url, 400, f'Parse error: {e}')
        return self._response(url, 200, 'Update succeeded')

    def _query(self, url, text, headers):
        try:
            result = self.ds.query(text)
        except Exception as e:
            return self._response(url, 400, f'Parse error: {e}')
        if result.type in ('SELECT', 'ASK'):
            return self._response(
                url, 200, result.serialize(format='json'),
                'application/sparql-results+json')
        return self._response(
            url, 200, result.graph.serialize(format='nt'),
            'application/n-triples')

    def _graph_store(self, url, method, graph_uri):
        g = self.ds.graph(URIRef(graph_uri))
        if method.upper() in ('GET', 'HEAD'):
            if not len(g):
                return self._response(url, 404, 'No such graph')
            return self._response(
                url, 200, g.serialize(format='nt'), 'application/n-triples')
        if method.upper() == 'DELETE':
            if not len(g):
                return self._response(url, 404, 'No such graph')
            g.remove((None, None, None))
            return self._response(url, 204, '')
        return self._response(url, 405, 'fake Fuseki: method not allowed')

    @staticmethod
    def _response(url, status, body, content_type='text/plain'):
        r = requests.Response()
        r.status_code = status
        r._content = body if isinstance(body, bytes) else body.encode('utf-8')
        r.headers['Content-Type'] = content_type
        r.encoding = 'utf-8'
        r.url = url
        return r


class DeleteNanopubRouteTests(unittest.TestCase):

    def setUp(self):
        self.fuseki = FakeFuseki()
        fake = self.fuseki

        def request(session, method, url, *args, **kwargs):
            return fake.handle(session, method, url, *args, **kwargs)

        for patcher in (
            patch.object(Config, 'FUSEKI_BASE_URL', FAKE_FUSEKI),
            patch.object(Config, 'SECRET_KEY', SECRET),
            patch.object(requests.sessions.Session, 'request', request),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        app = Flask(__name__)
        app.config['TESTING'] = True
        app.register_blueprint(ontology)
        self.client = app.test_client()

    def delete(self, entity_uri):
        token = jwt.encode(
            {'reqId': REQ_ID,
             'exp': datetime.datetime.now(datetime.timezone.utc)
             + datetime.timedelta(seconds=600)},
            SECRET, algorithm='HS256')
        return self.client.delete(
            '/ontology/nanopub/', json={'entity_uri': entity_uri},
            headers={'Authorization': f'Bearer {token}'})

    def inferred_types(self):
        return set(self.fuseki.ds.graph(INFERRED).triples(
            (None, RDF.type, None)))

    def test_every_update_sent_on_delete_is_valid_sparql(self):
        """Each SPARQL update a nanopub delete sends to Fuseki parses
        under the SPARQL 1.1 update grammar."""
        np_uri = NP + 'abc'
        self.fuseki.seed_nanopub(np_uri)
        self.fuseki.ds.graph(INFERRED).add(
            (URIRef(np_uri + '#sample'), RDF.type, CLASS_A))

        self.delete(np_uri)

        self.assertTrue(self.fuseki.updates)
        for text in self.fuseki.updates:
            with self.subTest(update=text):
                try:
                    prepareUpdate(text)
                except Exception as e:
                    self.fail(f'invalid SPARQL update: {e}')

    def test_delete_removes_only_that_nanopubs_inferred_types(self):
        """Deleting a nanopub clears its four graphs and removes the
        inferred rdf:type triples of its subjects from the inferred graph,
        leaving other nanopubs' and other graphs' type triples alone."""
        np_uri = NP + 'abc'
        other_uri = NP + 'xyz'
        self.fuseki.seed_nanopub(np_uri)
        self.fuseki.seed_nanopub(other_uri)
        inferred = self.fuseki.ds.graph(INFERRED)
        inferred.add((URIRef(np_uri), RDF.type, CLASS_A))
        inferred.add((URIRef(np_uri + '#sample'), RDF.type, CLASS_B))
        kept = (URIRef(other_uri + '#sample'), RDF.type, CLASS_A)
        inferred.add(kept)
        elsewhere = (URIRef(np_uri + '#sample'), RDF.type, CLASS_B)
        self.fuseki.ds.graph(OTHER_GRAPH).add(elsewhere)

        resp = self.delete(np_uri)

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body['message'], 'ok')
        self.assertEqual(set(body['report']['graphs_deleted']),
                         {np_uri + s for s in SUFFIXES})
        for suffix in SUFFIXES:
            self.assertEqual(self.fuseki.triples_in(np_uri + suffix), 0)
        self.assertTrue(body['report']['inferred_cleanup']['ok'])
        self.assertEqual(self.inferred_types(), {kept})
        self.assertIn(elsewhere, self.fuseki.ds.graph(OTHER_GRAPH))
        for suffix in SUFFIXES:
            self.assertEqual(self.fuseki.triples_in(other_uri + suffix), 1)

    def test_delete_of_missing_nanopub_reports_no_graphs(self):
        """Deleting a nanopub that has no graphs in Fuseki answers 200
        "No graphs found" with an empty graphs_deleted list."""
        self.fuseki.seed_nanopub(NP + 'xyz')

        resp = self.delete(NP + 'missing')

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body['message'], 'No graphs found')
        self.assertEqual(body['report']['graphs_deleted'], [])

    def test_successful_delete_carries_request_id_header(self):
        """A successful delete answers with the responseId header set to
        the token's reqId, which resfulservice checks."""
        np_uri = NP + 'abc'
        self.fuseki.seed_nanopub(np_uri)

        resp = self.delete(np_uri)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['message'], 'ok')
        self.assertEqual(resp.headers.get('responseId'), REQ_ID)

    def test_missing_nanopub_delete_carries_request_id_header(self):
        """The 200 answer for a nanopub with no graphs also carries the
        responseId header set to the token's reqId."""
        self.fuseki.seed_nanopub(NP + 'xyz')

        resp = self.delete(NP + 'missing')

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get('responseId'), REQ_ID)

    def test_failed_clear_answers_502(self):
        """When Fuseki refuses the CLEAR of an existing nanopub's graphs,
        the delete answers 502 and reports nothing deleted, instead of a
        200 "No graphs found"."""
        np_uri = NP + 'abc'
        self.fuseki.seed_nanopub(np_uri)
        real_update = self.fuseki._update

        def refuse_clear(url, text):
            if 'CLEAR' in text:
                return self.fuseki._response(url, 500, 'fake Fuseki: clear refused')
            return real_update(url, text)
        self.fuseki._update = refuse_clear

        resp = self.delete(np_uri)

        self.assertEqual(resp.status_code, 502)
        body = resp.get_json()
        self.assertEqual(body['message'], 'Failed to delete nanopub graphs')
        self.assertEqual(body['report']['graphs_deleted'], [])
        for suffix in SUFFIXES:
            self.assertEqual(self.fuseki.triples_in(np_uri + suffix), 1)

    def test_delete_of_already_deleted_nanopub_removes_leftover_inferred_types(self):
        """Inferred types left behind by an earlier delete, whose cleanup
        failed, are removed when the nanopub is deleted again, even though
        its graphs are already gone."""
        np_uri = NP + 'abc'
        inferred = self.fuseki.ds.graph(INFERRED)
        inferred.add((URIRef(np_uri + '#sample'), RDF.type, CLASS_A))
        kept = (URIRef(NP + 'xyz#sample'), RDF.type, CLASS_A)
        inferred.add(kept)

        resp = self.delete(np_uri)

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body['message'], 'No graphs found')
        self.assertTrue(body['report']['inferred_cleanup']['ok'])
        self.assertEqual(self.inferred_types(), {kept})


if __name__ == '__main__':
    unittest.main()
