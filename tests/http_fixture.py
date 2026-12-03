import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from html.parser import HTMLParser
from http.client import HTTPConnection
from threading import Event, Lock, Thread
from urllib.parse import urlencode

from press.web import serve_workshop
from press.workbench import open_workbench
from press.rigwork import open_rig_site


class PageParser(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.current = None
        self.in_details = False
        self.detail_chunks = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, pairs):
        attributes = dict(pairs)
        if tag == 'form':
            self.current = (attributes['action'], {})
            self.forms.append(self.current)
        if tag == 'input' and self.current is not None and 'name' in attributes:
            self.current[1][attributes['name']] = attributes.get('value', '')
        if tag == 'pre' and attributes.get('id') == 'details':
            self.in_details = True

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current = None
        if tag == 'pre':
            self.in_details = False

    def handle_data(self, data):
        if self.in_details:
            self.detail_chunks.append(data)

    @property
    def details(self):
        return json.loads(''.join(self.detail_chunks))

    def form(self, action):
        (fields,) = [fields for route, fields in self.forms if route == action]
        return fields.copy()


@dataclass(frozen=True)
class Reply:
    status: int
    html: str

    @property
    def page(self):
        return PageParser(self.html)

    @property
    def data(self):
        return self.page.details


@dataclass
class Gate:
    pause: bool
    drop: bool
    reached: Event = field(default_factory=Event)
    released: Event = field(default_factory=Event)

    def wait(self):
        if not self.reached.wait(15):
            raise AssertionError('HTTP request did not reach the expected checkpoint')


class DeliveryGates:
    def __init__(self):
        self._lock = Lock()
        self._gates = {}

    @contextmanager
    def arm(self, phase, request_id, *, pause=False, drop=False):
        key = (phase, request_id)
        gate = Gate(pause, drop)
        with self._lock:
            if key in self._gates:
                raise AssertionError('checkpoint already armed')
            self._gates[key] = gate
        try:
            yield gate
        finally:
            gate.released.set()
            with self._lock:
                if self._gates.get(key) is gate:
                    self._gates.pop(key)

    def __call__(self, phase, request_id):
        with self._lock:
            gate = self._gates.pop((phase, request_id), None)
        if gate is None:
            return True
        gate.reached.set()
        if gate.pause and not gate.released.wait(15):
            raise AssertionError('paused HTTP request was never resumed')
        return not gate.drop


class Client:
    def __init__(self, server, workbench, gates, executor):
        self.port = server.server_port
        self.workbench = workbench
        self.gates = gates
        self.executor = executor

    def request(self, method, path, form=None):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=20)
        try:
            if form is None:
                conn.request(method, path)
            else:
                conn.request(method, path, urlencode(form), {'Content-Type': 'application/x-www-form-urlencoded'})
            response = conn.getresponse()
            return Reply(response.status, response.read().decode('utf-8'))
        finally:
            conn.close()

    def get(self, path):
        return self.request('GET', path)

    def post(self, path, form):
        return self.request('POST', path, form)

    def begin_post(self, path, form):
        return self.executor.submit(self.post, path, form)


@contextmanager
def running_workshop(directory):
    workbench = open_workbench(directory)
    gates = DeliveryGates()
    with serve_workshop(workbench, port=0, delivery=gates) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                yield Client(server, workbench, gates, executor)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise AssertionError('HTTP fixture did not shut down')


@contextmanager
def running_rig(directory, delivery=None):
    rig_site = open_rig_site(directory, delivery=delivery)
    gates = DeliveryGates()
    with serve_workshop(rig_site, port=0, delivery=gates) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                yield Client(server, rig_site, gates, executor)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise AssertionError('rig fixture did not shut down')
