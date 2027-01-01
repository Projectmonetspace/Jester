"""Lists of businesses: the map, the websites and the workbook, with a played internet."""
import json
import threading

import httpx
import pytest

from jester_core.tools import ToolError, places
from jester_core.tools.files import Files
from jester_core.tools.places import CONFIRMED, NO_SITE, OTHER_NAME, Lists, Place, Refused, Web, join, names_it, read

xl = pytest.importorskip("openpyxl")
CITY = [{"category": "boundary", "boundingbox": ["18.3", "18.7", "73.6", "74.1"], "display_name": "Pune, Maharashtra, India"}]


def node(i, name, lat=18.5, lon=73.8, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"name": name, "amenity": "dentist", **{k.replace("__", ":"): v for k, v in tags.items()}}}


class Net:
    """A played internet: {address: HTML, or (status, headers, body)}. Remembers what was asked."""

    def __init__(self, elements=(), pages=None, city=CITY, hosts=None, map_status=None, city_status=None):
        self.elements, self.pages, self.city, self.seen = list(elements), dict(pages or {}), city, []
        self.hosts, self.map_status, self.city_status = hosts or {}, list(map_status or []), list(city_status or [])

    def __call__(self, request):
        url = str(request.url)
        self.seen.append((request.method, url))
        if url.startswith(places.CITY_URL):
            return httpx.Response(self.city_status.pop(0) if self.city_status else 200, json=self.city)
        if url in places.MAP_URLS:
            self.query = dict(httpx.QueryParams(request.content.decode()))["data"]
            status = self.map_status.pop(0) if self.map_status else 200
            return httpx.Response(status, json={"elements": self.elements} if status == 200 else {})
        got = self.pages.get(url)
        if got is None:
            return httpx.Response(404, text="")
        if isinstance(got, str):
            return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, content=got.encode())
        return httpx.Response(got[0], headers=got[1], text=got[2])

    def web(self):
        def resolve(host, *a, **k):
            if host == "gone.example.org":
                raise OSError("unknown")
            return [(2, 1, 6, "", (self.hosts.get(host, "93.184.216.34"), 0))]
        w = Web(httpx.Client(transport=httpx.MockTransport(self)), resolve)
        w.proxied = False
        return w


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(places, "MAP_WAITS_S", (0, 0))
    monkeypatch.setattr(places, "CITY_WAITS_S", (0, 0, 0))


def make(net, tmp_path, **args):
    lists = Lists(Files([str(tmp_path)]), net.web)
    said = lists.run({"kinds": "amenity=dentist", "city": "Pune", "count": 10, "path": "list.xlsx", **args})
    book = xl.load_workbook(tmp_path / args.get("path", "list.xlsx"))
    rows = [tuple(c or "" for c in r) for r in book["Businesses"].iter_rows(values_only=True)]
    return said, rows[0], {r[0]: dict(zip(rows[0], r)) for r in rows[1:]}, [r[0] for r in book["About this list"].iter_rows(values_only=True)]


def test_from_the_map_over_the_website_to_the_workbook(tmp_path):
    net = Net([node(1, "Smile Dental Clinic", website="smile.example.com", addr__street="MG Road", addr__housenumber="7", addr__city="Pune"),
               node(2, "Varad Dental", 18.6, phone="+91 98765 43210"), {"type": "node", "id": 3, "tags": {"amenity": "dentist"}}],
              {"https://smile.example.com": '<title>Smile Dental Clinic, Pune</title><h1>Smile Dental Clinic</h1><a href="/contact-us">Contact</a>',
               "https://smile.example.com/contact-us": '<a href="tel:+91-20-2567-1234">Call</a> <a href="mailto:hello@smile.example.com?subject=x">Mail</a>'})
    said, head, rows, notes = make(net, tmp_path)
    smile, varad = rows["Smile Dental Clinic"], rows["Varad Dental"]
    assert head == places.COLUMNS and len(rows) == 2                         # the one without a name is no row
    assert (smile["Address"], smile["Phone"], smile["E-mail"]) == ("7 MG Road, Pune", "+91-20-2567-1234", "hello@smile.example.com")
    assert smile["Checked"] == CONFIRMED and smile["Source of the contacts"].startswith("https://smile.example.com")
    assert smile["Source of the entry"] == "https://www.openstreetmap.org/node/1"
    assert varad["Checked"] == NO_SITE and varad["Phone"] == "+91 98765 43210" and varad["E-mail"] == ""
    assert notes[0].startswith("2 of 10 businesses: 8 fewer than you asked for") and places.CREDIT in notes
    assert 'nwr["amenity"="dentist"](18.300000,73.600000,18.700000,74.100000)' in net.query
    assert "2 of 10" in said and "98765" not in said and "hello@" not in said                    # contacts go into the file, not to the model
    assert {m for m, u in net.seen if "smile" in u} == {"GET"}


def test_a_website_of_somebody_else_gives_nothing(tmp_path):
    net = Net([node(1, "Smile Dental Clinic", website="https://parked.example.com", phone="+91 20 1111 2222")],
              {"https://parked.example.com": "<h1>Buy this domain</h1><a href='tel:+1 800 555 0199'>Call</a>"})
    row = make(net, tmp_path)[2]["Smile Dental Clinic"]
    assert row["Checked"] == OTHER_NAME and row["Phone"] == "+91 20 1111 2222"


def test_the_phone_number_alone_is_only_a_hint(tmp_path):
    net = Net([node(1, "Dr Rao", website="https://rao.example.com", phone="+91 20 1111 2222")],
              {"https://rao.example.com": "<h1>Our practice</h1><a href='tel:02011112222'>Call</a><a href='mailto:all@rao.example.com'>Mail</a>"})
    row = make(net, tmp_path)[2]["Dr Rao"]
    assert row["Checked"] == places.ONLY_PHONE and (row["Phone"], row["E-mail"]) == ("+91 20 1111 2222", "")
    net.pages["https://rao.example.com"] = "<h1>Dr Rao</h1><a href='tel:02011112222'>Call</a>"
    row = make(net, tmp_path, path="b.xlsx")[2]["Dr Rao"]
    assert row["Checked"] == CONFIRMED and row["Phone"] == "02011112222"       # as the business writes it, and once


def test_a_clinic_of_the_same_name_in_another_city_is_not_this_one(tmp_path):
    net = Net([node(1, "Smile Dental Clinic", website="https://smile.example.com"), node(2, "Smile Dental Clinic", 18.6, website="https://smile-pune.example.com")],
              {"https://smile.example.com": "<h1>Smile Dental Clinic</h1><p>Market Street, Leeds</p><a href='tel:+44 113 555 0100'>Call</a>",
               "https://smile-pune.example.com": "<h1>Smile Dental Clinic</h1><p>FC Road, Pune 411004</p><a href='tel:+91 20 2567 1234'>Call</a>"})
    lists = Lists(Files([str(tmp_path)]), net.web)
    lists.run({"kinds": "amenity=dentist", "city": "Pune, India", "count": 10, "path": "two.xlsx"})
    rows = {r[4]: r for r in xl.load_workbook(tmp_path / "two.xlsx")["Businesses"].iter_rows(min_row=2, values_only=True)}
    assert rows["https://smile-pune.example.com"][2] == "+91 20 2567 1234" and rows["https://smile-pune.example.com"][5] == CONFIRMED
    assert rows["https://smile.example.com"][2] is None and rows["https://smile.example.com"][5] == places.ONLY_NAME


def test_each_contact_has_its_own_source(tmp_path):
    net = Net([node(1, "Smile Dental Clinic", website="https://smile.example.com", phone="+91 20 9999 0000")],
              {"https://smile.example.com": "<h1>Smile Dental Clinic Pune</h1><a href='/contact'>Contact</a><a href='/about'>About</a>",
               "https://smile.example.com/contact": "<a href='tel:+91 20 2567 1234'>Call</a>",
               "https://smile.example.com/about": "<a href='mailto:hello@smile.example.com'>Mail</a>"})
    row = make(net, tmp_path)[2]["Smile Dental Clinic"]
    assert row["Source of the contacts"].split("\n") == [
        "+91 20 2567 1234: https://smile.example.com/contact", "+91 20 9999 0000: https://www.openstreetmap.org/node/1",
        "hello@smile.example.com: https://smile.example.com/about"]


def test_no_more_websites_are_read_than_you_were_told(tmp_path):
    net = Net([node(i, f"Clinic number{i}", 18.5 + i / 100, website=f"https://c{i}.example.com") for i in range(1, 30)], {})
    lists = Lists(Files([str(tmp_path)]), net.web)
    args = {"kinds": "amenity=dentist", "city": "Pune", "count": 5, "path": "list.xlsx"}
    assert "read up to 10 of their own websites" in lists.check(args).prompt
    lists.run(args)
    assert len({httpx.URL(u).host for _, u in net.seen if ".example.com" in u}) == 10


def test_a_file_that_comes_while_it_looks_is_left_alone_and_the_list_is_kept(tmp_path):
    net = Net([node(1, "Varad Dental", phone="+91 98765 43210")])
    lists = Lists(Files([str(tmp_path)]), lambda: (tmp_path / "list.xlsx").write_text("yours") and net.web())
    said = lists.run({"kinds": "amenity=dentist", "city": "Pune", "count": 1, "path": "list.xlsx"})
    assert (tmp_path / "list.xlsx").read_text() == "yours" and "left alone" in said and "list (2).xlsx" in said
    assert xl.load_workbook(tmp_path / "list (2).xlsx")["Businesses"]["A2"].value == "Varad Dental"


def test_doubles_are_found_as_by_comparing_everything_with_everything():
    import copy
    import random
    rng = random.Random(7)

    def slow(found):
        out, twice = [], 0
        for p in found:
            old = next((o for o in out if places._same(o, p)), None)
            if old is None:
                out.append(p)
                continue
            twice += 1
            places._merge(old.phones, p.phones, places.digits)
            places._merge(old.emails, p.emails, str.casefold)
            old.address, old.website = old.address or p.address, old.website or p.website
        return out, twice
    for _ in range(30):
        found = [Place(f"Clinic {rng.randrange(25)}", rng.choice(["", "1 A Road", "2 B Road"]), [f"+91 20 1234 {rng.randrange(20):04}"] if rng.random() < .6 else [],
                       website=f"https://s{rng.randrange(20)}.example.com" if rng.random() < .5 else "",
                       lat=rng.choice([None, 18.5 + rng.randrange(6) * 0.0008]), lon=73.8) for _ in range(120)]
        (a, n), (b, m) = join(copy.deepcopy(found)), slow(copy.deepcopy(found))
        assert n == m and [(p.name, p.address, p.phones, p.website) for p in a] == [(p.name, p.address, p.phones, p.website) for p in b]


@pytest.mark.parametrize("url,hosts,why", [
    ("http://192.168.1.1/admin", {}, "not on the public internet"),
    ("http://localhost:80/", {}, "not on the public internet"),
    ("http://router.local/", {}, "not on the public internet"),
    ("https://inside.example.org/", {"inside.example.org": "10.0.0.5"}, "not on the public internet"),
    ("https://six.example.org/", {"six.example.org": "fe80::1%eth0"}, "not on the public internet"),
    ("https://gone.example.org/", {}, "not on the public internet"),
    ("https://user:pw@example.org/", {}, "not an ordinary web address"),
    ("https://example.org:8443/", {}, "not an ordinary web address")])
def test_an_address_in_the_map_cant_reach_into_your_network(url, hosts, why):
    net = Net(hosts=hosts)
    with pytest.raises(Refused, match=why):
        net.web().page(url)
    assert not net.seen


def test_nor_can_a_redirect():
    net = Net(pages={"https://example.org/": (302, {"location": "http://10.0.0.5/"}, "")})
    with pytest.raises(Refused, match="not on the public"):
        net.web().page("https://example.org/")
    assert not any("10.0.0.5" in u for _, u in net.seen)


@pytest.mark.parametrize("robots,may", [
    ("User-agent: *\nDisallow: /", False), ("User-agent: *\nDisallow: /private", True), (None, True), ((503, {}, ""), False)])
def test_a_site_that_doesnt_want_programs_is_left_alone(robots, may):
    pages = {"https://example.org/": "<h1>Hello</h1>"}
    if robots:
        pages["https://example.org/robots.txt"] = robots
    net = Net(pages=pages)
    if may:
        assert "Hello" in net.web().page("https://example.org/")[1]
    else:
        with pytest.raises(Refused, match="asks programs not to"):
            net.web().page("https://example.org/")
        assert ("GET", "https://example.org/") not in net.seen


def test_what_is_a_contact():
    text, phones, mails, _ = read("""<script>var x = "script@bad.com 020 9999 9999"</script>
      <script type="application/ld+json">{"@graph": [{"@type": "Dentist", "name": "Smile", "telephone": "+91 20 1234 5678", "email": "a@smile.in"}]}</script>
      <p>Since 1998 - 2024. Order 1234567890123456789. logo@2x.png no-reply@smile.in b@smile.in</p>""")
    assert phones == ["+91 20 1234 5678"] and mails == ["a@smile.in", "b@smile.in"] and "Smile" in text and "script@bad" not in text
    assert read("<p>Call us: (020) 4122 5502 or 1998 - 2024</p>")[1] == ["(020) 4122 5502"]
    assert read("<p>\x00<a href=<<>> <div")[1:3] == ([], [])


@pytest.mark.parametrize("name,text,yes", [
    ("Smile Dental Clinic", "Welcome to SMILE dental clinic!", True), ("Café Müller", "cafe muller", True),
    ("Dental Clinic", "We are a dentist. Best care clinic for you, dental", False),          # nothing that sets it apart
    ("Varad Dental Clinic & Implant Centre", "Varad implant experts", True), ("Varad Dental", "Vara", False)])
def test_whose_website_it_is(name, text, yes):
    assert names_it(text, name) is yes


def test_doubles_are_joined_and_branches_are_not():
    a = Place("Clove Dental", "Baner", ["+91 20 1111 1111"], lat=18.50, lon=73.80)
    twin = Place("Clove dental", "", ["020 11111111"], ["x@clove.in"], lat=18.5005, lon=73.80)
    branch = Place("Clove Dental", "Kothrud", ["+91 20 1111 1111"], lat=18.55, lon=73.80)
    listed = Place("Clove Dental", "Baner", source="https://maps.example.com")                # from a page: no position
    got, twice = join([a, twin, branch, listed])
    assert [p.address for p in got] == ["Baner", "Kothrud"] and twice == 2 and got[0].emails == ["x@clove.in"] and got[0].phones == ["+91 20 1111 1111"]


def test_rows_found_on_pages_are_added_with_their_source(tmp_path):
    net = Net([node(1, "Varad Dental", phone="+91 98765 43210")], {"https://new.example.com": "<h1>New Smile Pune</h1>"})
    rows = make(net, tmp_path, add=[{"name": "New Smile", "website": "new.example.com", "source": "https://listing.example.com/p"},
                                    {"name": "varad dental", "phone": "09876543210", "source": "https://listing.example.com/p"}])[2]
    assert len(rows) == 2 and rows["New Smile"]["Checked"] == CONFIRMED and rows["New Smile"]["Source of the entry"] == "https://listing.example.com/p"
    with pytest.raises(ToolError, match="needs a name and source"):
        make(net, tmp_path, path="b.xlsx", add=[{"name": "No source"}])


def test_a_name_that_looks_like_a_formula_stays_a_name(tmp_path):
    make(Net([node(1, '=HYPERLINK("http://x","y")')]), tmp_path)
    cell = xl.load_workbook(tmp_path / "list.xlsx")["Businesses"]["A2"]
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")


@pytest.mark.parametrize("change,why", [
    ({"kinds": "dentist"}, "OpenStreetMap tags"), ({"kinds": 'amenity=x"];out;'}, "OpenStreetMap tags"), ({"city": ""}, "which city"),
    ({"count": 500}, "1 to 200"), ({"path": "a.csv"}, "end in .xlsx"), ({"path": "../out.xlsx"}, "outside the folders")])
def test_what_it_wont_do(tmp_path, change, why):
    net = Net()
    lists = Lists(Files([str(tmp_path)]), net.web)
    args = {"kinds": "amenity=dentist", "city": "Pune", "path": "list.xlsx", **change}
    assert lists.check(args) is None
    with pytest.raises(ToolError, match=why):
        lists.run(args)
    assert not net.seen


def test_it_asks_first_and_never_writes_over_a_file(tmp_path):
    lists = Lists(Files([str(tmp_path)]), Net().web)
    args = {"kinds": "amenity=dentist,healthcare=dentist", "city": "Pune", "count": 100, "path": "list.xlsx"}
    ask = lists.check(args)
    assert "OpenStreetMap" in ask.prompt and "up to 200" in ask.prompt and "list.xlsx" in ask.prompt and "Pune" in ask.prompt
    (tmp_path / "list.xlsx").write_text("mine")
    with pytest.raises(ToolError, match="already exists"):
        lists.run(args)
    assert (tmp_path / "list.xlsx").read_text() == "mine"


def test_nothing_found_makes_no_file(tmp_path):
    with pytest.raises(ToolError, match="no such businesses"):
        make(Net([]), tmp_path)
    with pytest.raises(ToolError, match="no town"):
        make(Net([node(1, "A")], city=[]), tmp_path)
    assert not list(tmp_path.iterdir())


def test_a_busy_map_is_asked_again_and_then_said(tmp_path):
    net = Net([node(1, "Varad")], map_status=[504, 429, 504, 504])
    assert "Varad" in make(net, tmp_path)[2]
    with pytest.raises(ToolError, match="504.*busy"):
        make(Net([node(1, "Varad")], map_status=[504] * 9), tmp_path, path="b.xlsx")
    assert not (tmp_path / "b.xlsx").exists()


def test_stop_ends_it_without_a_file(tmp_path):
    cancel = threading.Event()
    net = Net([node(i, f"Clinic number{i}", 18.3 + i / 100, website=f"https://s{i}.example.com") for i in range(1, 30)])
    lists = Lists(Files([str(tmp_path)]), net.web)
    real = net.__class__.__call__

    def stop_at_first_site(self, request):
        if "example.com" in str(request.url):
            cancel.set()
        return real(self, request)
    net.__class__ = type("Net2", (Net,), {"__call__": stop_at_first_site})
    with pytest.raises(ToolError, match="stopped"):
        lists.run({"kinds": "amenity=dentist", "city": "Pune", "path": "list.xlsx"}, cancel)
    assert not list(tmp_path.iterdir()) and sum("example.com" in u for _, u in net.seen) < 29


def test_when_the_time_is_over_the_rest_is_called_unchecked(tmp_path, monkeypatch):
    monkeypatch.setattr(places, "ALL_SITES_S", -1)
    row = make(Net([node(1, "Varad", website="https://v.example.com")]), tmp_path)[2]["Varad"]
    assert row["Checked"] == places.NO_TIME and row["Phone"] == ""


def test_the_tool_is_there_only_with_a_folder(tmp_path):
    from jester_core.config import load
    from jester_core.tools.kit import Kit
    cfg = load(None)
    cfg.files["folders"] = [str(tmp_path)]
    kit = Kit(cfg)
    assert "places.list" in kit.box.all() and "places.list" in kit.worker_box(files=True).all()
    assert "places.list" not in kit.worker_box(files=False).all()
    cfg.files["folders"] = []
    assert "places.list" not in Kit(cfg).box.all()
    json.dumps(kit.box.all()["places.list"].params)


def test_a_moment_of_trouble_while_finding_the_city_is_no_reason_to_give_up(tmp_path):
    asked = lambda net: sum(u.startswith(places.CITY_URL) for _, u in net.seen)  # noqa: E731
    net = Net([node(1, "Varad")], city_status=[629, 503])
    assert "1 of 10" in make(net, tmp_path)[0] and asked(net) == 3
    for status, times in ((429, 3), (403, 1)):                  # it stays busy; it says no
        net = Net([node(1, "Varad")], city_status=[status] * 5)
        with pytest.raises(places.ToolError, match=str(status)):
            make(net, tmp_path, path="b.xlsx")
        assert asked(net) == times and not (tmp_path / "b.xlsx").exists()


def test_as_many_websites_at_once_as_the_computer_should_read_now(tmp_path):
    """The number is asked for again before each website: a computer that gets busy reads fewer, one that is free again more."""
    lists, lock, now, most = Lists(Files([str(tmp_path)])), threading.Lock(), [0], []
    room, done = [3], []
    lists.workers = lambda: room[0]

    def work(n):
        with lock:
            now[0] += 1
            most.append((len(done), now[0]))
        threading.Event().wait(0.01)
        with lock:
            now[0] -= 1
            done.append(n)
            if len(done) == 15:
                room[0] = 1

    lists._side_by_side(work, list(range(40)), lambda: False)
    assert sorted(done) == list(range(40))
    assert max(n for _, n in most) == 3 and max(n for at, n in most if at >= 18) == 1


def test_a_stop_lets_nobody_wait_for_a_turn(tmp_path):
    lists, over, done = Lists(Files([str(tmp_path)])), threading.Event(), []
    lists.workers = lambda: 1

    def work(n):
        done.append(n)
        over.set()

    lists._side_by_side(work, list(range(20)), over.is_set)
    assert len(done) == 20                                 # each is still told that there was no time for it
