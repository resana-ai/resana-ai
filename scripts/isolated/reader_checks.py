"""Read the public guides with native Chromium input. Return only counts and check locations."""

import re
from collections import Counter
from contextlib import closing, contextmanager
from time import monotonic

# Expected destinations are independent of the event handlers in the manual.
SCENES = {
    "features": ("start", "all", "advanced"),
    "ai": ("ask", "run", "review"),
    "tools": ("flows", "classes", "verify"),
    "access": ("consent", "scopes", "decline"),
    "connections": ("handoff", "contract", "events"),
    "docker": ("environment", "start", "verify"),
    "kubernetes": ("render", "apply", "resources"),
    "ansible": ("controller", "check", "publish"),
    "infrastructure": ("preview", "plan", "preview"),
    "vagrant": ("host", "guest", "audit"),
    "flux": ("source", "sync", "inspect"),
}
FEATURE = ("steps", "example", "verify")
SIZES = [(1440, 1000), (375, 844)]


class Miss(Exception):
    """A failed expectation with a static reason code."""


def require(condition, reason):
    if not condition:
        raise Miss(reason)


# Use the painted area. The centre of an SVG group can be transparent, obscured
# by its numbered pin, or part of another device. Never synthesise DOM events.
POINT = """([selector, index, keyboard]) => {
  const el = document.querySelectorAll(selector)[index];
  if (!el || !el.getClientRects().length || el.disabled) return null;
  const graphic = el instanceof SVGElement;
  const scene = graphic ? el.ownerSVGElement : el;
  scene.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
  if (keyboard) {
    if (!el.matches('button,a[href]') || el.closest('[inert]')) return null;
    el.focus({preventScroll:true});
    if (document.activeElement !== el) return null;
    if (el.closest("figcaption") && (!el.classList.contains("chosen") ||
        !el.closest("figure").querySelectorAll(".plate-part")[index].classList.contains("chosen")))
      return null;
  }
  const pieces = el.matches("g.iso-piece")
    ? [...scene.querySelectorAll('.iso-piece:not([data-i="0"])')].filter(
        node => node.dataset.part === el.dataset.part)
    : [el];
  const boxes = pieces.map(node => [node, node.getBoundingClientRect()])
    .sort(([,a],[,b]) => b.width*b.height - a.width*a.height);
  const fractions = graphic ? [0.5,0.3,0.7,0.15,0.85,0.06,0.94] : [0.5];
  for (const [node, box] of boxes) {
    for (const v of fractions) for (const u of fractions) {
      const x = Math.round(box.x+box.width*u), y = Math.round(box.y+box.height*v);
      const top = document.elementFromPoint(x,y);
      if (top && node.contains(top)) return [x,y];
    }
  }
  return null;
}"""

CHAPTER = """([id, title, lang]) => {
  const all = s => [...document.querySelectorAll(s)];
  const head = document.querySelector("#reader h1");
  const link = all("#rail-list [aria-current=page]");
  const plate = document.querySelector("#reader .guide-plate");
  const parts = all("#reader .plate-part");
  const buttons = all("#reader figcaption button");
  const sections = all("#reader .chapter-section > h2:first-child");
  const toc = all("#reader .toc button");
  const inside = el => {
    const r=el.getBoundingClientRect();
    return r.width > 0 && r.left >= -1 && r.right <= innerWidth+1 &&
      el.scrollWidth <= el.clientWidth+1;
  };
  return {
    heading: head === document.activeElement && !!head.innerText.trim() &&
      (!title || head.textContent.trim() === title.trim()) &&
      head.getBoundingClientRect().top >= document.querySelector("header").getBoundingClientRect().bottom-1 &&
      head.getBoundingClientRect().bottom <= innerHeight,
    current: location.hash === "#"+id && link.length === 1 && link[0].hash === "#"+id &&
      !document.querySelector("#chapters.visible") && !document.querySelector("#content").inert,
    outline: sections.length > 0 && toc.length === sections.length &&
      sections.every((h,i) => h.textContent.trim() && h.textContent.trim() === toc[i].textContent.trim()),
    overflow: document.documentElement.scrollWidth <= innerWidth+1 &&
      all("#reader .read-page, #reader h1, #reader h2, #reader .feature-paths a, #reader .card-link").every(inside),
    drawing: plate?.dataset.scene === id && !!plate.ariaLabel &&
      plate.querySelector('svg[aria-hidden=true]') && !plate.getAnimations({subtree:true}).length &&
      parts.length === 3 && parts.every((p,i) => {
        const box = p.getBoundingClientRect(), svg = p.ownerSVGElement.getBoundingClientRect();
        const x = box.x+box.width/2;
        const stage = lang==="fa" ? 2-i : i;
        return box.width > 0 && box.height > 0 &&
          x >= svg.x + stage*svg.width/3 && x <= svg.x+(stage+1)*svg.width/3;
      }),
    alternatives: buttons.length === 3 && buttons.every(b => inside(b) && !b.disabled &&
      b.tabIndex === 0 && b.innerText.trim() && b.getBoundingClientRect().height >= 43.5),
  };
}"""

DESTINATION = """([id, section, index]) => {
  const h = document.querySelector('#section-'+section+' > h2');
  if (!h || h !== document.activeElement || !h.innerText.trim()) return false;
  const r=h.getBoundingClientRect();
  if (r.top < document.querySelector("header").getBoundingClientRect().bottom-1 ||
      r.bottom > innerHeight+1 || document.documentElement.scrollWidth > innerWidth+1) return false;
  if (id !== "infrastructure" || index === 1) return true;
  const key = index === 0 ? "tofu" : "terraform";
  return document.querySelector(".engine-pick [aria-pressed=true]")?.dataset.engine === key &&
    (new URL(location.href).searchParams.get("engine") || "tofu") === key;
}"""


class Visit:
    def __init__(self, result, folder, lang, size, deadline):
        self.result = result
        self.count = result["passed"]
        self.lang = lang
        self.path = f"{folder}/docs/explore.html?lang={lang}"
        self.width, self.height = size
        self.mobile = self.width == 375
        self.deadline = deadline
        self.topic = "tour"
        self.errors = set()

    def issue(self, reason, index=None):
        self.result["errors"][reason] += 1
        if len(self.result["locations"]) < 72:
            row = {"path": self.path + "#" + self.topic, "width": self.width, "check": reason}
            if index is not None:
                row["index"] = index
            self.result["locations"].append(row)

    @contextmanager
    def check(self, name, index=None):
        try:
            yield
        except Miss as error:
            self.issue(name + "-" + error.args[0], index)
        except Exception:
            # Playwright messages may contain page contents and request URLs.
            self.issue(name + "-browser", index)
        else:
            self.count[name] += 1

    def activate(self, selector, index=0, *, graphic=False):
        keyboard = not (graphic or self.mobile)
        point = self.page.evaluate(POINT, [selector, index, keyboard])
        require(point, "target")
        if keyboard:
            self.page.keyboard.press("Enter")
        elif self.mobile:
            self.page.touchscreen.tap(*point)
        else:
            self.page.mouse.click(*point)

    def controls(self):
        page = self.page
        with self.check("labels"):
            require(page.evaluate("""lang => {
              const fa = lang==="fa", q = id => document.getElementById(id);
              const drawer = fa ? "فصل‌های راهنما" : "Guide chapters";
              const search = fa ? "جست‌وجوی مستندات" : "Search the docs";
              return q("nav").ariaLabel === (fa?"راهنما":"Guide") &&
                q("chapters-toggle").ariaLabel === drawer && q("chapters").ariaLabel === drawer &&
                q("chapters-toggle").getAttribute("aria-controls") === "chapters" &&
                q("mobile-find").ariaLabel === search && q("find-topic").ariaLabel === search &&
                q("mobile-find").getAttribute("aria-controls") === "chapters" &&
                q("drawer-close").ariaLabel === (fa?"بستن فهرست":"Close menu") &&
                q("query").ariaLabel === (fa?"جست‌وجو در این بخش":"Search this section") &&
                q("language").ariaLabel && q("theme").ariaLabel &&
                [...q("rail-list").querySelectorAll("a")].every(a=>a.textContent.trim());
            }""", self.lang), "navigation")
        if self.mobile:
            for opener in ("chapters-toggle", "mobile-find"):
                with self.check(opener):
                    self.activate("#" + opener)
                    require(page.evaluate("""() => document.activeElement.id==="find-topic" &&
                      document.querySelector("#chapters-toggle").ariaExpanded==="true" &&
                      document.querySelector("#mobile-find").ariaExpanded==="true" &&
                      document.querySelector("#content").inert && document.querySelector("header").inert
                    """), "open")
                    page.keyboard.press("Shift+Tab")
                    require(page.evaluate("document.activeElement.hash==='#library'"), "last")
                    page.keyboard.press("Tab")
                    require(page.evaluate("document.activeElement.id==='find-topic'"), "wrap")
                    page.keyboard.press("Escape")
                    require(page.evaluate("""opener => document.activeElement.id===opener &&
                      !document.querySelector("#chapters.visible") &&
                      document.querySelector("#chapters-toggle").ariaExpanded==="false" &&
                      document.querySelector("#mobile-find").ariaExpanded==="false" &&
                      !document.querySelector("header").inert && !document.querySelector("#content").inert
                    """, opener), "return")
        for shortcut in ("/", "Control+k", "Meta+k"):
            with self.check("search"):
                page.locator("#theme").focus()
                page.keyboard.press(shortcut)
                require(page.evaluate("document.activeElement.id==='find-topic'"), "focus")
                field = page.locator("#find-topic")
                field.fill("zzzz-no-such-manual-chapter-77")
                require(page.locator("#rail-list .empty-topic").is_visible(), "empty")
                page.keyboard.press("Escape")
                require(page.evaluate("""() => document.activeElement.id==="find-topic" &&
                  !document.activeElement.value && !document.querySelector("#rail-list a[hidden]")"""), "reset")
                page.keyboard.press("Escape")
                require(page.evaluate("document.activeElement.id") == (
                    "theme" if self.mobile else "content"
                ), "return")

    def diagrams(self, panel, parts):
        page = self.page
        tour = panel == "drawing"
        self.topic = "tour" if tour else "system"
        alternate = "#tabs [role=tab]" if tour else "#components button"
        pins = f"#{panel} [data-pin]"
        devices = page.evaluate("""id => {
          const box=document.getElementById(id), svg=box.querySelector("svg[data-iso][data-live]");
          if (!svg || !box.ariaLabel || svg.getAnimations({subtree:true}).length) return [];
          return [...box.querySelectorAll("[data-pin]")].map((pin,i) => {
            const regular= document.querySelectorAll(id==="drawing"?"#tabs button":"#components button")[i];
            if (!regular || !pin.ariaLabel?.includes(regular.querySelector("span").textContent)) return -1;
            return [...svg.querySelectorAll(".iso-piece")].findIndex(
              p=>Number(p.dataset.i)>0 && p.dataset.part===pin.dataset.pin);
          });
        }""", panel)
        require(len(devices) == parts and min(devices) >= 0, "devices")
        # Begin off the default. Every input must actually change the selected item.
        for mode in ("device", "pin", "alternative"):
            for index in [*range(1, parts), 0]:
                with self.check(mode, index):
                    if mode == "device":
                        self.activate(f"#{panel} .iso-piece", devices[index], graphic=True)
                    elif mode == "alternative" and tour and not self.mobile:
                        self.page.keyboard.press("ArrowLeft" if self.lang == "fa" else "ArrowRight")
                    else:
                        self.activate(pins if mode == "pin" else alternate, index)
                    require(page.evaluate("""([tour, pins, alternate, i]) => {
                      const items=[...document.querySelectorAll(alternate)], action=items[i];
                      const selected=document.querySelectorAll(pins+"[aria-pressed=true]");
                      if (selected.length !== 1 || Number(selected[0].dataset.index)!==i ||
                          items.some((el,n)=>el.getAttribute(tour?"aria-selected":"aria-expanded")!==String(n===i)))
                        return false;
                      if (!tour) {
                        const text=document.getElementById(action.getAttribute("aria-controls"));
                        return text.id==="part-"+i && text.getClientRects().length && text.querySelector("a").innerText.trim();
                      }
                      const step=JSON.parse(document.querySelector("#content-data").textContent).tour[i];
                      return document.querySelector("#instructions").getAttribute("aria-labelledby")===action.id &&
                        document.querySelector("#step-name").textContent===step[document.documentElement.lang][0] &&
                        document.querySelector("#feature-page").hash==="#guide/"+step.id;
                    }""", [tour, pins, alternate, index]), "selection")

    def rail(self, topic):
        if self.mobile and not self.page.evaluate("!!document.querySelector('#chapters.visible')"):
            self.activate("#chapters-toggle")
        self.activate(f'#rail-list a[href="#{topic}"]')

    def anchors(self):
        page = self.page
        for topic in ("steps", "system", "tour", "library"):
            self.topic = topic
            with self.check("anchor"):
                self.rail(topic)
                page.wait_for_function("id => document.activeElement.id===id", arg=topic)
                require(page.evaluate("""id => {
                  const area=document.getElementById(id), box=area.getBoundingClientRect();
                  return location.hash==="#"+id && !document.querySelector("#chapters.visible") &&
                    area.querySelector("h1,h2")?.innerText.trim() && box.top < innerHeight &&
                    box.top >= document.querySelector("header").getBoundingClientRect().bottom-1 &&
                    document.documentElement.scrollWidth <= innerWidth+1;
                }""", topic), "position")

    def arrive(self, topic):
        # Give hashchange a turn. The no-script fallback has links with the
        # same fragment, so location.hash alone does not prove navigation.
        self.page.wait_for_function("""id => location.hash==="#"+id &&
            document.querySelector("#reader .guide-plate")?.dataset.scene===id
        """, arg=topic, timeout=1100)

    def workloads(self, units):
        page = self.page
        pick = "#section-resources .unit-pick button"
        require(page.locator(pick).count() == page.locator("[data-workload]").count() == len(units), "count")
        order = sorted(range(len(units)), key=lambda i: units[i] == "api")
        for mode in ("workload", "workload-text"):
            for i in order:
                with self.check(mode, i):
                    if mode == "workload":
                        self.activate("[data-workload]", i, graphic=True)
                        require(page.evaluate(DESTINATION, [self.topic, "resources", 2]), "destination")
                    else:
                        self.activate(pick, i)
                    require(page.evaluate("""([i,name,key]) =>
                      document.querySelector(".workload.selected")?.dataset.workload === String(i) &&
                      document.querySelector("#section-resources [aria-pressed=true]")?.dataset.unit === name &&
                      document.querySelector("#section-resources .unit-state code")?.textContent === key &&
                      document.documentElement.scrollWidth <= innerWidth+1
                    """, [i, units[i], self.keys[i]]), "selection")

    def chapter(self, topic, title=None):
        page = self.page
        self.topic = topic
        if topic.startswith("guide/"):
            if not page.evaluate("!!document.querySelector('#section-all .card-link')"):
                self.rail("features")
                self.arrive("features")
            self.activate(f'#section-all .card-link[href="#{topic}"]')
        else:
            self.rail(topic)
        self.arrive(topic)
        state = page.evaluate(CHAPTER, [topic, title, self.lang])
        for name, passed in state.items():
            if not passed:
                self.issue(name)
        if topic == "features":
            cards = page.locator("#section-all .card-link").evaluate_all("links => links.map(a=>a.hash)")
            require(cards == self.cards, "cards")
        for mode in ("hotspot", "caption"):
            for index, section in enumerate(SCENES.get(topic, FEATURE)):
                with self.check(mode, index):
                    if mode == "hotspot":
                        self.activate("#reader .plate-part", index, graphic=True)
                    else:
                        self.activate("#reader .guide-plate figcaption button", index)
                    require(page.evaluate(DESTINATION, [topic, section, index]), "destination")
        if topic == "kubernetes":
            with self.check("units"):
                self.workloads(self.units)

    def run(self, context, url, product):
        def local(route):
            if route.request.method == "GET" and route.request.url.startswith(url + "/"):
                route.continue_()
            else:
                self.errors.add("request")
                route.abort()

        context.route("**/*", local)
        page = self.page = context.new_page()
        page.set_default_timeout(1500)
        page.on("pageerror", lambda _: self.errors.add("javascript"))
        page.on("console", lambda m: self.errors.add("console") if m.type == "error" else None)
        page.on("response", lambda r: self.errors.add("http") if r.status >= 400 else None)
        page.goto(f"{url}/{self.path}", timeout=7000)
        data = page.evaluate("""async () => {
          await document.fonts.ready;
          const data=JSON.parse(document.getElementById("content-data").textContent);
          return {id:data.id, units:data.ops.components, keys:data.ops.components.map(c=>data.ops.resources[c].key),
            chapters:data.chapters.map(c=>[c.id,c[document.documentElement.lang][0]])};
        }""")
        require(data["id"] == product and data["chapters"] and data["units"], "data")
        require(all(re.fullmatch("[a-z0-9-]+", key) for key, _ in data["chapters"]), "slug")
        self.units, self.keys = data["units"], data["keys"]
        self.cards = ["#guide/" + key for key, _ in data["chapters"]]
        require(page.evaluate("""([width,lang]) => innerWidth===width &&
          document.documentElement.lang===lang && document.documentElement.dir===(lang==="fa"?"rtl":"ltr") &&
          matchMedia("(prefers-reduced-motion:reduce)").matches
        """, [self.width, self.lang]), "viewport")
        if not page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"):
            self.issue("overflow")
        self.controls()
        if self.mobile and page.evaluate("!!document.querySelector('#chapters.visible')"):
            # An opener failure must not mask the rest of this guide.
            page.reload(timeout=7000)
        for name, parts in (("drawing", 3), ("architecture", 4)):
            with self.check(name):
                self.diagrams(name, parts)
        self.anchors()
        with self.check("reference-search"):
            page.keyboard.press("/")
            require(page.evaluate("document.activeElement.id==='query'"), "focus")
        with self.check("search-result"):
            page.keyboard.press("Control+k")
            field = page.locator("#find-topic")
            require(page.evaluate("document.activeElement.id==='find-topic'"), "focus")
            field.fill(self.cards[0][1:])
            page.keyboard.press("ArrowDown")
            require(page.evaluate("document.activeElement.hash") == self.cards[0], "arrow")
            page.keyboard.press("Enter")
            self.arrive(self.cards[0][1:])
            require(page.evaluate("document.activeElement.matches('#reader h1')"), "heading")
        for topic in SCENES:
            require(monotonic() < self.deadline, "time")
            with self.check("chapter"):
                self.chapter(topic)
        for key, title in data["chapters"]:
            require(monotonic() < self.deadline, "time")
            with self.check("feature"):
                self.chapter("guide/" + key, title)


def assess(browser, origin, folders, report):
    """Check each locale and size independently, and fail only after collecting the matrix."""
    start = monotonic()
    result = report["reader"] = {
        "passed": Counter(), "errors": Counter(), "locations": [], "visits": 0, "clean": 0,
    }
    for folder, (code, _, _) in folders.items():
        for lang in ("en", "fa"):
            for size in SIZES:
                visit = Visit(result, folder, lang, size, start + 665)
                if monotonic() >= visit.deadline:
                    visit.issue("budget")
                    continue
                before = result["errors"].total()
                result["visits"] += 1
                with visit.check("visit"):
                    with closing(browser.new_context(
                        viewport={"width": visit.width, "height": visit.height},
                        locale=lang, color_scheme="dark", reduced_motion="reduce",
                        service_workers="block", has_touch=visit.mobile, is_mobile=visit.mobile,
                    )) as context:
                        visit.run(context, origin, code)
                for error in sorted(visit.errors):
                    visit.issue(error)
                if result["errors"].total() == before:
                    result["clean"] += 1
    result["seconds"] = round(monotonic() - start)
    if result["errors"] or result["clean"] != 18 * 2 * len(SIZES):
        raise RuntimeError("Public guide reader checks failed")
