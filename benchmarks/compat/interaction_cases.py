"""Local application examples. Expected answers stay outside the served scripts."""

from html import escape
from textwrap import dedent


def case(key, button, before, after, body, script, *, field=None, language="en", settle_ms=None):
    task = dict(id=key, path=f"/examples/{key}.html", language=language,
                button=button, target_id="receipt", before=before, after=after)
    if field:
        task["field"] = dict(name=field[0], value=field[1])
    if settle_ms is not None:
        task.update(wait_ms=4000, settle_ms=settle_ms)
    if 'id="go"' not in body:
        body += f'<button id="go" type="button">{escape(button)}</button>'
    page = f"""<!doctype html>
<html lang="{language}"><meta charset="utf-8"><title>Local task</title>
<body>
{dedent(body).strip()}
<output id="receipt">{escape(before)}</output>
<script>
(() => {{
  const one = selector => document.querySelector(selector);
  const all = selector => Array.from(document.querySelectorAll(selector));
  const labels = selector => all(selector).map(el => el.textContent.trim()).join(', ');
  const act = handler => one('#go').addEventListener('click', handler);
  const show = text => {{ one('#receipt').textContent = text; }};
  {dedent(script).strip()}
}})();
</script>
</body></html>"""
    return task, page.encode("utf-8")


def checkout():
    yield case("shipping-quote", "Get quote", "Enter postal code", "411001 · 3 parcels · ₹210",
        """<form><label>Postal code <input name="pin"></label>
          <input name="qty" value="3" type="hidden">
          <button name="rate" value="140">Express</button>
          <button id="go" name="rate" value="70">Get quote</button></form>""",
        """one('form').addEventListener('submit', e => {
          e.preventDefault();
          const data = new FormData(e.target, e.submitter);
          show(data.get('pin') + ' · ' + data.get('qty') + ' parcels · ₹' +
               data.get('qty') * data.get('rate'));
        });""", field=("Postal code", "411001"))

    yield case("event-extras", "Calculate extras", "No extras quoted", "Tea + Lunch = €14",
        """<form><input name="extra" type="checkbox" checked value="Tea">
          <input name="extra" type="checkbox" value="Tour">
          <input name="extra" type="checkbox" checked disabled value="Parking">
          <input name="extra" type="checkbox" checked value="Lunch"></form>""",
        """act(() => {
          const prices = {Tea:2, Tour:15, Parking:6, Lunch:12};
          const extras = new FormData(one('form')).getAll('extra');
          show(extras.join(' + ') + ' = €' + extras.reduce((sum, key) => sum + prices[key], 0));
        });""")

    yield case("gift-address", "Send to recipient", "Home address", "Mira / Utrecht / gift",
        """<form id="order"><input name="city" value="Paris"></form>
          <form id="gift"><label>Recipient <input name="who"></label></form>
          <input form="gift" name="city" value="Utrecht">
          <button form="gift" id="go" name="kind" value="gift">Send to recipient</button>""",
        """document.addEventListener('submit', e => {
          e.preventDefault();
          const details = new FormData(e.submitter.form, e.submitter);
          show(Array.from(details.values()).join(' / '));
        });""", field=("Recipient", "Mira"))

    yield case("size-exchange", "Exchange for large", "Size M", "L · one change · was M",
        """<form><input type="radio" checked name="size" value="M">
          <input type="radio" name="size" value="L"></form>""",
        """const form = one('form');
        const previous = new FormData(form).get('size');
        let changes = 0;
        form.addEventListener('change', () => changes++);
        act(() => {
          const large = one('[value=L]');
          large.click();
          large.click();
          const size = new FormData(form).getAll('size').join(',');
          show(size + ' · ' + (changes === 1 ? 'one change' : changes) + ' · was ' + previous);
        });""")

    yield case("wait-list", "Join next train", "Sold out", "10:30 · 2 seats",
        """<select><option disabled selected>10:00</option><option>11:15</option></select>
          <input aria-label="Seat count" value="1">""",
        """act(() => {
          const times = one('select'), seats = one('input').value;
          const queued = new Option('10:30', 'wait');
          times.add(queued, times.options[1]);
          times.remove(0);
          times.value = queued.value;
          show(times.options[times.selectedIndex].label + ' · ' + seats + ' seats');
        });""", field=("Seat count", "2"))

    yield case("workshop-swap", "Cambiar taller", "Mañana completa", "Arte, Cine · A/C",
        """<form><select name="workshop" multiple>
          <option value="A" selected>Arte</option><option value="B" selected>Baile</option>
          <option value="C">Cine</option></select></form>""",
        """act(() => {
          const list = one('select');
          list.options[1].selected = false;
          list.options[2].selected = true;
          const labels = Array.from(list.selectedOptions, item => item.text);
          const codes = new FormData(list.form).getAll('workshop');
          show(labels.join(', ') + ' · ' + codes.join('/'));
        });""", language="es")

    yield case("invoice-toggle", "Add business invoice", "Personal purchase", "invoice=company&vat=AT42",
        """<form><input name="invoice" value="personal" type="hidden">
          <fieldset disabled><input name="vat" value="AT42"></fieldset>
          <input name="preview" value="yes"></form>""",
        """act(() => {
          one('fieldset').disabled = false;
          const payload = new FormData(one('form'));
          payload.set('invoice', 'company');
          payload.delete('preview');
          show(new URLSearchParams(payload).toString());
        });""")


def editors():
    yield case("mention-insert", "Insert teammate", "Empty comment", "Ask @Rina next · caret 9",
        '<textarea aria-label="Comment"></textarea>',
        """act(() => {
          const box = one('textarea'), start = box.value.indexOf('@');
          box.focus();
          box.setSelectionRange(start, box.value.indexOf(' ', start));
          box.value = box.value.slice(0, box.selectionStart) + '@Rina' + box.value.slice(box.selectionEnd);
          box.setSelectionRange(start + 5, start + 5);
          show(box.value + ' · caret ' + box.selectionStart);
        });""", field=("Comment", "Ask @ri next"))

    yield case("edit-slug", "Save permalink", "Draft only", "hello-delta · saved",
        """<label>Post title <input></label><a href="/draft">Draft</a>
          <button id="go" disabled>Save permalink</button>""",
        """one('input').addEventListener('input', e => {
          const slug = e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, '-');
          one('a').href = '/posts/' + slug;
          one('#go').disabled = slug.length < 3;
        });
        act(() => {
          const slug = new URL(one('a').href).pathname.split('/').pop();
          show(slug + ' · saved');
        });""", field=("Post title", "Hello, Delta"))

    yield case("repair-address", "Review address", "Address pending", "Missing apartment · Apartment",
        """<form><input required aria-label="Street"><input required aria-label="Apartment">
          <input aria-label="Landmark"></form>""",
        """act(() => {
          const empty = all('input[required]').filter(el => !el.value.trim());
          for (const el of empty) el.setAttribute('aria-invalid', 'true');
          empty[0].focus();
          const errors = all('[aria-invalid=true]').map(el => el.getAttribute('aria-label').toLowerCase());
          show('Missing ' + errors.join(', ') + ' · ' + document.activeElement.getAttribute('aria-label'));
        });""", field=("Street", "18 North Ave"))

    yield case("dedupe-tags", "Apply labels", "No labels", "red, blue, green · 3",
        '<input aria-label="Tags"><ul><li>red</li></ul>',
        """act(() => {
          const tags = new Set(all('li').map(el => el.textContent));
          for (const value of one('input').value.split(',')) tags.add(value.trim().toLowerCase());
          one('ul').replaceChildren(...Array.from(tags, tag => {
            const item = document.createElement('li');
            item.textContent = tag;
            return item;
          }));
          show(labels('li') + ' · ' + one('ul').childElementCount);
        });""", field=("Tags", "Blue, red, GREEN, blue"))

    yield case("redact-note", "Hide account", "Unreviewed", "Pay •••• today · 4 hidden",
        '<textarea aria-label="Memo"></textarea><p></p>',
        """act(() => {
          const box = one('textarea'), note = one('p');
          const [prefix, account, suffix] = box.value.split(' ');
          const mask = document.createElement('span');
          mask.textContent = '•'.repeat(account.length);
          note.replaceChildren(prefix + ' ', mask, ' ' + suffix);
          show(note.textContent + ' · ' + note.firstElementChild.textContent.length + ' hidden');
        });""", field=("Memo", "Pay 4912 today"))

    yield case("rename-section", "Renommer", "Plan initial", "Résumé / Résumé · Guide",
        """<input aria-label="Titre"><h2 id="intro">Introduction</h2>
          <nav><a href="#intro">Introduction</a><a href="#index">Index</a></nav>""",
        """act(() => {
          const heading = one('h2');
          heading.textContent = one('input').value;
          one('a[href="#' + heading.id + '"]').textContent = heading.textContent;
          document.title = heading.textContent + ' · Guide';
          show(one('nav a').textContent + ' / ' + document.title);
        });""", field=("Titre", "Résumé"), language="fr")

    yield case("undo-draft", "Undo edit", "No edits", "First draft · redo Second draft",
        '<textarea aria-label="Draft">First draft</textarea>',
        """const editor = one('textarea'), revisions = [editor.value];
        editor.addEventListener('input', () => revisions.push(editor.value));
        act(() => {
          const redo = revisions.pop();
          editor.value = revisions.at(-1);
          show(editor.value + ' · redo ' + redo);
        });""", field=("Draft", "Second draft"))


def catalog():
    yield case("rank-offers", "Cheapest first", "Supplier order", "Kite, Maple, Oak · $19",
        """<ol><li data-price="105">Oak</li><li data-price="19">Kite</li>
          <li data-price="19">Maple</li></ol>""",
        """act(() => {
          const list = one('ol');
          const offers = all('li').sort((a,b) => a.dataset.price - b.dataset.price);
          for (const offer of offers) list.appendChild(offer);
          show(labels('li') + ' · $' + list.firstElementChild.dataset.price);
        });""")

    yield case("library-filter", "Find available", "All titles", "Orbit, Eclipse · 2 of 4",
        """<label>Topic <input></label><ul><li data-topic="space">Orbit</li>
          <li data-topic="space" class="loan">Mars</li><li data-topic="oceans">Coral</li>
          <li data-topic="space">Eclipse</li></ul>""",
        """act(() => {
          const term = one('input').value.toLowerCase();
          const books = all('li');
          for (const book of books) book.hidden = book.dataset.topic !== term || book.matches('.loan');
          const visible = 'li:not([hidden])';
          show(labels(visible) + ' · ' + all(visible).length + ' of ' + books.length);
        });""", field=("Topic", "Space"))

    yield case("next-results", "次へ", "1–2 / 5", "京都, 大阪 · 3–4 / 5",
        '<ol data-offset="0"><li>東京</li><li>名古屋</li></ol>',
        """const cities = ['東京', '名古屋', '京都', '大阪', '神戸'];
        act(() => {
          const list = one('ol'), offset = Number(list.dataset.offset) + list.childElementCount;
          list.dataset.offset = offset;
          for (const [index, row] of all('li').entries()) row.textContent = cities[offset + index];
          show(labels('li') + ' · ' + (offset + 1) + '–' + (offset + list.childElementCount) +
               ' / ' + cities.length);
        });""", language="ja")

    yield case("compare-plans", "Show differences", "All features", "Seats, Export · 2 differences",
        """<table><tr><th>Seats</th><td>3</td><td>7</td></tr>
          <tr><th>Search</th><td>Yes</td><td>Yes</td></tr>
          <tr><th>Export</th><td>CSV</td><td>PDF</td></tr></table>""",
        """act(() => {
          for (const row of all('tr')) {
            const values = Array.from(row.querySelectorAll('td'), cell => cell.textContent);
            row.classList.toggle('different', new Set(values).size > 1);
          }
          show(labels('tr.different th') + ' · ' + all('tr.different').length + ' differences');
        });""")

    yield case("merge-inventory", "Receive shipment", "Stock 6", "A 7, B 2, C 3 · total 12",
        '<ul><li data-sku="A">4</li><li data-sku="B">2</li></ul>',
        """act(() => {
          for (const [sku, quantity] of [['A', 3], ['C', 3]]) {
            let row = one('li[data-sku="' + sku + '"]');
            if (!row) {
              row = one('ul').appendChild(document.createElement('li'));
              row.dataset.sku = sku;
            }
            row.textContent = Number(row.textContent) + quantity;
          }
          const rows = all('li'), total = rows.reduce((n, el) => n + Number(el.textContent), 0);
          show(rows.map(el => el.dataset.sku + ' ' + el.textContent).join(', ') + ' · total ' + total);
        });""")

    yield case("resolve-alias", "Find station", "No station selected", "München / MUC",
        """<input aria-label="Station"><dl><dt data-alias="munich">München</dt><dd>MUC</dd>
          <dt data-alias="vienna">Wien</dt><dd>VIE</dd></dl>""",
        """act(() => {
          const query = one('input').value.toLowerCase();
          const station = all('dt').find(item => item.dataset.alias === query);
          station.setAttribute('aria-current', 'true');
          show(one('[aria-current]').textContent + ' / ' + station.nextElementSibling.textContent);
        });""", field=("Station", "Munich"))

    yield case("basket-discount", "Apply coupon", "Subtotal $50.00", "SAVE20 · $42.00 due",
        """<input aria-label="Coupon"><ul><li data-qty="2" data-cents="2000">Bag</li>
          <li data-qty="1" data-cents="1000" class="excluded">Pass</li></ul>""",
        """act(() => {
          const coupon = one('input').value.toUpperCase(), rates = {SAVE20:0.2, VIP:0.5};
          const total = all('li').reduce((sum, row) => {
            const rate = row.classList.contains('excluded') ? 0 : rates[coupon];
            return sum + row.dataset.qty * row.dataset.cents * (1 - rate);
          }, 0);
          show(coupon + ' · $' + (total / 100).toFixed(2) + ' due');
        });""", field=("Coupon", "save20"))


def fragments():
    yield case("print-badges", "Prepare badges", "No badges", "P01 Lina, P02 Finn · 2 issued",
        """<template><li><b></b> <span></span></li></template><ul></ul>
          <input aria-label="Attendees">""",
        """act(() => {
          const batch = document.createDocumentFragment();
          for (const [i, name] of one('input').value.split(', ').entries()) {
            const entry = one('template').content.cloneNode(true);
            entry.querySelector('b').textContent = 'P' + String(i + 1).padStart(2, '0');
            entry.querySelector('span').textContent = name;
            batch.append(entry);
          }
          one('ul').appendChild(batch);
          show(labels('ul li') + ' · ' + one('ul').childElementCount + ' issued');
        });""", field=("Attendees", "Lina, Finn"))

    yield case("insert-itinerary", "Add transfer", "Direct journey", "Leeds, York, Durham, Newcastle",
        """<template><li>Leeds</li><li id="stop">Durham</li></template><ol></ol>""",
        """act(() => {
          const plan = document.importNode(one('template').content, true);
          const stop = plan.getElementById('stop');
          stop.insertAdjacentHTML('beforebegin', '<li>York</li>');
          stop.insertAdjacentHTML('afterend', '<li>Newcastle</li>');
          one('ol').replaceChildren(plan);
          show(labels('ol > li'));
        });""")

    yield case("promote-task", "Pin urgent", "Queue in arrival order", "Call, Email, Post · 1 pinned",
        """<ol><li>Email</li><li data-urgent>Call</li><li>Post</li></ol>""",
        """act(() => {
          const queue = one('ol'), urgent = document.createDocumentFragment();
          for (const job of all('[data-urgent]')) {
            job.classList.add('pinned');
            urgent.appendChild(queue.removeChild(job));
          }
          queue.insertBefore(urgent, queue.firstChild);
          show(labels('li') + ' · ' + all('.pinned').length + ' pinned');
        });""")

    yield case("update-alert", "Resolve incident", "Investigating", "Resolved / Database · archived",
        """<section><p data-status="open">Database</p></section>
          <template><p>Resolved / <strong></strong></p></template>""",
        """act(() => {
          const panel = one('section'), issue = panel.firstElementChild;
          const message = one('template').content.firstElementChild.cloneNode(true);
          message.querySelector('strong').textContent = issue.textContent;
          const old = panel.replaceChild(message, issue);
          show(panel.textContent + ' · ' + (old.isConnected ? 'open' : 'archived'));
        });""")

    yield case("expand-reply", "Show response", "Thread collapsed", "Question, Answer, Follow-up",
        """<ol><li>Question</li><li>Follow-up</li></ol>
          <template><article><p>Answer</p></article></template>""",
        """act(() => {
          const source = one('template').content.querySelector('article > p');
          const response = document.createElement('li');
          response.append(source.firstChild.cloneNode());
          const thread = one('ol');
          thread.insertBefore(response, thread.lastElementChild);
          show(labels('ol li'));
        });""")

    yield case("draft-preview", "Preview quote", "Preview blank", "A < B & C · 1 paragraph",
        """<textarea aria-label="Quote"></textarea><article></article>""",
        """act(() => {
          const quote = document.createElement('p');
          quote.appendChild(document.createTextNode(one('textarea').value));
          const article = one('article');
          article.innerHTML = quote.outerHTML;
          show(article.firstChild.textContent + ' · ' + article.childElementCount + ' paragraph');
        });""", field=("Quote", "A < B & C"))

    yield case("budget-chart", "Build legend", "Empty chart", "Rent 60%, Food 40% · 2 slices",
        """<svg></svg><ul><li data-amount="600">Rent</li><li data-amount="400">Food</li></ul>""",
        """act(() => {
          const chart = one('svg'), entries = all('li');
          const total = entries.reduce((n, el) => n + Number(el.dataset.amount), 0);
          for (const row of entries) {
            const slice = document.createElementNS(chart.namespaceURI, 'g');
            slice.setAttribute('aria-label', row.textContent + ' ' + row.dataset.amount * 100 / total + '%');
            chart.appendChild(slice);
          }
          const slices = all('svg g').filter(item => item instanceof SVGElement);
          show(slices.map(item => item.getAttribute('aria-label')).join(', ') + ' · ' + slices.length + ' slices');
        });""")


def events():
    yield case("delegate-removal", "Remove rice", "2 items", "Removed Rice · 1 left · Beans",
        """<ul><li><span>Rice</span><button id="go">Remove rice</button></li>
          <li><span>Beans</span><button>Remove beans</button></li></ul>""",
        """one('ul').addEventListener('click', e => {
          const item = e.target.closest('li');
          item.remove();
          show('Removed ' + item.querySelector('span').textContent + ' · ' +
               e.currentTarget.childElementCount + ' left · ' + labels('ul span'));
        });""")

    yield case("protect-seat", "Switch seats", "Aisle reserved", "Window occupied · keeping Aisle",
        """<form><input type="radio" checked name="seat" value="Aisle">
          <input type="radio" name="seat" value="Window" data-taken></form>""",
        """let refused;
        one('form').addEventListener('click', e => {
          if (e.target.checked && e.target.hasAttribute('data-taken')) {
            refused = e.target.value;
            e.preventDefault();
          }
        });
        act(() => {
          one('[data-taken]').click();
          show(refused + ' occupied · keeping ' + new FormData(one('form')).get('seat'));
        });""")

    yield case("cancel-subscription", "Cancel renewal", "Subscribed", "Account closed · 1 archive · 0 reminders",
        '<section data-state="open">Account</section>',
        """const reminders = new AbortController(), account = one('section');
        let archives = 0, pending = 0;
        account.addEventListener('close', () => archives++, {once:true});
        account.addEventListener('close', () => pending++, {signal:reminders.signal});
        act(() => {
          reminders.abort();
          account.dataset.state = 'closed';
          for (const source of ['billing','account']) account.dispatchEvent(new Event('close'));
          show(account.textContent + ' ' + account.dataset.state + ' · ' +
               archives + ' archive · ' + pending + ' reminders');
        });""")

    yield case("moderate-post", "Publish draft", "Pending review", "Blocked by review · 0 deliveries",
        """<form><label>Story <input></label><button id="go">Publish draft</button></form>""",
        """let deliveries = 0;
        const form = one('form');
        form.addEventListener('submit', e => {
          if (one('input').value.length < 12) {
            e.preventDefault();
            e.stopImmediatePropagation();
            Promise.resolve().then(() => show('Blocked by review · ' + deliveries + ' deliveries'));
          }
        }, true);
        form.addEventListener('submit', e => { e.preventDefault(); deliveries++; });""",
        field=("Story", "Too short"))

    yield case("inline-reply", "Reply", "Article open", "Reply to Amy · Comment · 0 page opens",
        """<article data-author="Amy"><aside><button id="go">Reply</button></aside>
          <textarea hidden aria-label="Comment"></textarea></article>""",
        """let pageOpens = 0;
        one('article').addEventListener('click', () => pageOpens++);
        one('aside').addEventListener('click', e => {
          e.stopPropagation();
          const box = one('textarea');
          box.hidden = false;
          box.focus();
          const author = e.target.closest('article').dataset.author;
          setTimeout(() => show('Reply to ' + author + ' · ' +
            document.activeElement.getAttribute('aria-label') + ' · ' + pageOpens + ' page opens'), 5);
        });""")

    yield case("move-card", "Start task", "Waiting", "Backlog → Active · Fix typo",
        """<section data-column="Backlog"><article><b>Fix typo</b>
          <button id="go">Start task</button></article></section>
          <section data-column="Active"></section>""",
        """document.addEventListener('click', e => {
          const card = e.target.closest('article');
          one('[data-column=Active]').append(card);
        }, true);
        one('[data-column=Backlog]').addEventListener('click', e => {
          const origin = e.composedPath().find(node => node.tagName === 'SECTION');
          const destination = e.target.closest('section');
          show(origin.dataset.column + ' → ' + destination.dataset.column + ' · ' + labels('section b'));
        });""")

    yield case("shortcut-command", "Run search", "Command idle", "Enter / oak / handled",
        '<input aria-label="Keyword">',
        """one('input').addEventListener('keydown', e => {
          if (e.key === 'Enter' && e.ctrlKey) {
            e.target.dataset.last = e.key + ' / ' + e.target.value;
            e.preventDefault();
          }
        });
        act(() => {
          const box = one('input');
          const ev = new KeyboardEvent('keydown', {key:'Enter', ctrlKey:true, cancelable:true});
          const proceed = box.dispatchEvent(ev);
          show(box.dataset.last + ' / ' + (proceed ? 'ignored' : 'handled'));
        });""", field=("Keyword", "oak"))


def routing():
    yield case("share-filter", "Copy link", "Private view", "/offers?city=S%C3%A3o+Paulo&kind=rail#fares",
        """<a href="/offers?ref=home&amp;kind=rail#fares">Share</a><input aria-label="City">""",
        """act(() => {
          const link = one('a'), url = new URL(link.href);
          url.searchParams.delete('ref');
          url.searchParams.set('city', one('input').value);
          url.searchParams.sort();
          link.href = url.toString();
          const share = new URL(link.href);
          show(share.pathname + share.search + share.hash);
        });""", field=("City", "São Paulo"))

    yield case("restore-facets", "Restore filters", "No filters", "Bus, Ferry · 2 modes",
        """<a href="?mode=sea&amp;mode=road&amp;mode=retired">Saved trip</a>
          <select multiple><option value="road">Bus</option><option value="air">Plane</option>
          <option value="sea">Ferry</option></select>""",
        """act(() => {
          const options = one('select'), query = new URL(one('a').href).searchParams;
          for (const option of options.options) option.selected = query.has('mode', option.value);
          const modes = Array.from(options.selectedOptions, choice => choice.label);
          show(modes.join(', ') + ' · ' + modes.length + ' modes');
        });""")

    yield case("edit-wizard", "Review previous step", "Step 3 · Payment", "Step 2 · Address · 18 North",
        """<ol><li>Items</li><li>Address</li><li>Payment</li></ol>""",
        """history.replaceState({step:2, address:'18 North'}, '', location.href);
        history.pushState({step:3}, '', location.href);
        addEventListener('popstate', e => {
          const state = e.state, page = all('li')[state.step - 1];
          page.setAttribute('aria-current', 'step');
          show('Step ' + state.step + ' · ' + labels('[aria-current=step]') + ' · ' + state.address);
        });
        act(() => history.back());""")

    yield case("route-breadcrumb", "Open chapter", "Index", "Science / Ocean / Unit 4",
        """<a href="../science/ocean/unit-4">Next</a><nav></nav>""",
        """act(() => {
          const route = new URL(one('a').getAttribute('href'), document.URL);
          for (const part of route.pathname.split('/').filter(Boolean)) {
            const item = document.createElement('span');
            item.textContent = (part[0].toUpperCase() + part.slice(1)).replace('-', ' ');
            one('nav').appendChild(item);
          }
          show(all('nav span').map(el => el.textContent).join(' / '));
        });""")

    yield case("resume-cart", "Save checkpoint", "Cart not saved", "2 × Tea · #4 · no new entry",
        '<article data-item="Tea"><input aria-label="Quantity"></article>',
        """act(() => {
          const start = history.length;
          const cart = {lines:[{item:one('article').dataset.item, qty:one('input').value}], revision:4};
          history.replaceState(cart, '', location.href);
          cart.lines.length = 0;
          const saved = history.state;
          show(saved.lines[0].qty + ' × ' + saved.lines[0].item + ' · #' + saved.revision +
               ' · ' + (history.length === start ? 'no new entry' : 'new entry'));
        });""", field=("Quantity", "2"))

    yield case("jump-section", "Find policy", "Contents", "Returns · 30 days",
        """<a href="#returns">Returns</a><section hidden id="returns">30 days</section>
          <section hidden id="terms">Terms</section>""",
        """act(() => {
          const original = location.href, link = one('a');
          history.pushState(null, '', link.href);
          const target = document.getElementById(location.hash.slice(1));
          target.hidden = false;
          history.replaceState(null, '', original);
          show(link.textContent + ' · ' + labels('section:not([hidden])'));
        });""")

    yield case("remove-filter", "Clear blue", "All colors", "red + green / page 1",
        '<a href="/search?tag=red&amp;page=4&amp;tag=blue&amp;tag=green">Saved search</a>',
        """act(() => {
          const saved = new URL(one('a').href), filters = saved.searchParams;
          filters.delete('tag', 'blue');
          filters.set('page', '1');
          const query = new URLSearchParams(saved.search);
          show(query.getAll('tag').join(' + ') + ' / page ' + query.get('page'));
        });""")


def preferences():
    yield case("recent-searches", "Search again", "History idle", "Oslo, Rome, Lima · 3 recent",
        '<input aria-label="Destination"><ol></ol>',
        """localStorage.setItem('recent', JSON.stringify(['Rome', 'Oslo', 'Lima', 'Pune']));
        act(() => {
          const prior = JSON.parse(localStorage.getItem('recent'));
          const unique = Array.from(new Set([one('input').value, ...prior])).slice(0, 3);
          localStorage.setItem('recent', JSON.stringify(unique));
          for (const city of JSON.parse(localStorage.getItem('recent'))) {
            one('ol').appendChild(document.createElement('li')).textContent = city;
          }
          show(labels('li') + ' · ' + one('ol').childElementCount + ' recent');
        });""", field=("Destination", "Oslo"))

    yield case("restore-draft", "Recover review", "Review blank", "Bright and quiet · restored once",
        '<textarea aria-label="Review"></textarea>',
        """sessionStorage.setItem('draft', JSON.stringify({body:'Bright and quiet', rev:2}));
        function recover() {
          const draft = JSON.parse(sessionStorage.getItem('draft'));
          if (!draft) return false;
          one('textarea').value = draft.body;
          sessionStorage.removeItem('draft');
          return true;
        }
        act(() => {
          const restored = recover();
          show(one('textarea').value + ' · ' + (restored && !recover() ? 'restored once' : 'stale'));
        });""")

    yield case("temporary-locale", "Use English", "Langue par défaut", "English / Français",
        """<ul><li lang="fr">Français</li><li lang="en">English</li></ul>""",
        """localStorage.setItem('language', 'fr');
        const label = () => {
          const language = sessionStorage.getItem('language') || localStorage.getItem('language');
          return one('li[lang=' + language + ']').textContent;
        };
        act(() => {
          sessionStorage.setItem('language', 'en');
          const preview = label();
          sessionStorage.clear();
          show(preview + ' / ' + label());
        });""", language="fr")

    yield case("dismiss-notice", "Dismiss notice", "2 notices", "1 remaining · Version 2",
        """<aside data-key="welcome">Getting started</aside><aside data-key="update">Version 2</aside>""",
        """act(() => {
          const dismissed = one('aside').dataset.key;
          document.cookie = 'dismiss=' + dismissed + '; path=/';
          const saved = document.cookie.split('; ').find(s => s.startsWith('dismiss=')).slice(8);
          for (const item of all('aside')) item.hidden = item.dataset.key === saved;
          const visible = 'aside:not([hidden])';
          show(all(visible).length + ' remaining · ' + labels(visible));
        });""")

    yield case("migrate-preferences", "Upgrade workspace", "Legacy settings", "compact · 25 rows · 1 setting",
        '<section data-density="normal"></section>',
        """localStorage.setItem('density', 'compact');
        localStorage.setItem('limit', '25');
        act(() => {
          const prefs = {density:localStorage.getItem('density'), rows:+localStorage.getItem('limit')};
          localStorage.setItem('settings', JSON.stringify(prefs));
          for (const key of ['density', 'limit']) localStorage.removeItem(key);
          const current = JSON.parse(localStorage.getItem('settings'));
          one('section').dataset.density = current.density;
          show(one('section').dataset.density + ' · ' + current.rows + ' rows · ' + localStorage.length + ' setting');
        });""")

    yield case("toggle-bookmark", "Remove from favorites", "2 saved", "Saved Kyoto · Osaka removed",
        """<ul><li data-id="A">Kyoto</li><li data-id="B">Osaka</li></ul>
          <button id="go" aria-pressed="true" data-place="B">Remove from favorites</button>""",
        """localStorage.setItem('stars', 'A,B');
        act(e => {
          const button = e.currentTarget, stars = new Set(localStorage.getItem('stars').split(','));
          stars.delete(button.dataset.place);
          localStorage.setItem('stars', Array.from(stars).join(','));
          button.setAttribute('aria-pressed', String(stars.has(button.dataset.place)));
          for (const place of all('li')) place.classList.toggle('star', stars.has(place.dataset.id));
          if (button.matches('[aria-pressed=false]')) show('Saved ' + labels('.star') + ' · ' +
            labels('li:not(.star)') + ' removed');
        });""")

    yield case("resume-reading", "Resume book", "Start at cover", "Chapter 3 · Frost · next Dawn",
        """<ol><li>Cloud</li><li>Rain</li><li>Frost</li><li>Dawn</li></ol>""",
        """sessionStorage.setItem('page', '3');
        act(() => {
          const page = Number(sessionStorage.getItem('page'));
          const chapters = all('li');
          chapters[page - 1].setAttribute('aria-current', 'page');
          sessionStorage.setItem('page', page + 1);
          const next = chapters[Number(sessionStorage.getItem('page')) - 1];
          show('Chapter ' + page + ' · ' + labels('[aria-current=page]') + ' · next ' + next.textContent);
        });""")


def asynchronous():
    yield case("departures-board", "Refresh board", "Board empty", "A 08:40, B 08:25 · 2 routes",
        '<ul></ul>',
        """const departure = (name, time, delay) =>
          new Promise(resolve => setTimeout(() => resolve(name + ' ' + time), delay));
        act(async () => {
          const ordered = await Promise.all([departure('A','08:40',15), departure('B','08:25',1)]);
          for (const route of ordered) one('ul').appendChild(document.createElement('li')).textContent = route;
          show(labels('li') + ' · ' + one('ul').childElementCount + ' routes');
        });""")

    yield case("retry-transfer", "Retry transfer", "Transfer queued", "Delivered parcel 42 · 2 attempts",
        '<article data-parcel="42"></article>',
        """let tries = 0;
        async function send() {
          if (++tries === 1) throw new Error('busy');
          const parcel = one('article');
          parcel.dataset.status = 'Delivered';
          show(parcel.dataset.status + ' parcel ' + parcel.dataset.parcel + ' · ' + tries + ' attempts');
        }
        act(() => send().catch(error => {
          if (error.message === 'busy') setTimeout(send, 5);
        }));""")

    yield case("abort-upload", "Cancel upload", "Uploading", "Cancelled by user · 0 files posted",
        '<ol></ol>',
        """act(() => {
          const user = new AbortController(), session = new AbortController();
          const stopped = AbortSignal.any([user.signal, session.signal]);
          const upload = setTimeout(() => one('ol').appendChild(document.createElement('li')), 3);
          stopped.addEventListener('abort', () => {
            clearTimeout(upload);
            setTimeout(() => show(stopped.reason + ' · ' + one('ol').childElementCount + ' files posted'), 8);
          });
          user.abort('Cancelled by user');
          session.abort('Disconnected');
        });""")

    yield case("preview-payment", "Preview total", "No estimate", "Subtotal 20 → tax 3 → total 23",
        '<input aria-label="Amount"><ol></ol>',
        """function log(message) {
          one('ol').appendChild(document.createElement('li')).textContent = message;
        }
        act(() => {
          const subtotal = Number(one('input').value);
          let tax = 0;
          setTimeout(() => {
            log('total ' + (subtotal + tax));
            show(all('li').map(row => row.textContent).join(' → '));
          }, 5);
          Promise.resolve().then(() => { tax = subtotal * 0.15; log('tax ' + tax); });
          log('Subtotal ' + subtotal);
        });""", field=("Amount", "20"))

    yield case("partial-import", "Import rows", "Import idle", "Ada, Sol · 1 rejected",
        '<ol></ol><textarea aria-label="Rows"></textarea>',
        """act(async () => {
          const rows = one('textarea').value.split(';');
          const results = await Promise.allSettled(rows.map(async row => {
            const [name, qty] = row.split(',');
            if (!(Number(qty) > 0)) throw new Error('Invalid quantity');
            return name;
          }));
          for (const entry of results) {
            if (entry.status === 'fulfilled') one('ol').appendChild(document.createElement('li')).textContent = entry.value;
          }
          show(labels('li') + ' · ' + (rows.length - one('ol').childElementCount) + ' rejected');
        });""", field=("Rows", "Ada,3;Max,0;Sol,1"))

    yield case("expire-hold", "Reserve seat", "Available", "B12 released · 1 seat available",
        '<ol><li data-state="free">B12</li><li data-state="sold">B13</li></ol>',
        """act(() => {
          const seat = one('[data-state=free]');
          seat.dataset.state = 'held';
          const expiry = AbortSignal.timeout(8);
          expiry.addEventListener('abort', () => {
            if (expiry.reason.name === 'TimeoutError' && seat.dataset.state === 'held') {
              seat.dataset.state = 'free';
              show(seat.textContent + ' released · ' + all('[data-state=free]').length + ' seat available');
            }
          });
        });""")

    yield case("load-chapters", "Load book", "Book closed", "I, II, III · 3 of 3 loaded",
        '<ol data-total="3"></ol>',
        """act(e => {
          const button = e.currentTarget, list = one('ol');
          button.disabled = true;
          const chapters = ['I','II','III'];
          function next() {
            list.appendChild(document.createElement('li')).textContent = chapters.shift();
            if (chapters.length) return setTimeout(next, 2);
            button.remove();
            show(labels('li') + ' · ' + list.childElementCount + ' of ' + list.dataset.total + ' loaded');
          }
          setTimeout(next, 2);
        });""")

    yield case("delayed-pickup", "Reserve pickup", "Choose store", "Pune · 16:00 · reservation 1",
        """<input aria-label="Store"><section></section>
          <template><button id="go" disabled>Reserve pickup</button></template>""",
        """let reservations = 0;
        one('input').addEventListener('input', e => {
          const store = e.target.value;
          setTimeout(() => {
            one('section').replaceChildren(one('template').content.cloneNode(true));
            const reserve = one('#go');
            reserve.addEventListener('click', () => {
              const details = store + ' · ' + reserve.dataset.time + ' · reservation ' + ++reservations;
              show('Checking ' + details);
              setTimeout(() => {
                const receipt = one('#receipt').cloneNode(false);
                receipt.textContent = details;
                document.body.replaceChild(receipt, one('#receipt'));
              }, 80);
            });
            setTimeout(() => {
              reserve.dataset.time = '16:00';
              reserve.disabled = false;
            }, 40);
          }, 40);
        });""", field=("Store", "Pune"), settle_ms=40)


def cases():
    for group in (checkout, editors, catalog, fragments, events, routing, preferences, asynchronous):
        for task, html in group():
            yield dict(task, group=group.__name__), html
