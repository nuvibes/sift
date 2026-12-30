import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { ANSWERS } from './insights-fit-answers';

/*
 * Every Insights tile fits its room at every width the board is read at: no tile blank, no two
 * of its lines of text over each other or over its drawing, no text cut at an edge, the headline
 * and the heavy number always drawn whole, and the page never wider than the window. Each answer
 * carries every tile its period can draw, at its longest.
 *
 * A text box is a line of a text node, as tall as its line rather than its glyphs. A box a
 * truncating element (an ellipsis or a line clamp) cuts across is drawn as cut on purpose; any
 * other edge it reaches is a cut. A letter drawn in place of a missing picture is a picture. A
 * sentence that is all its tile says is drawn whole; one naming something, which can be of any
 * length, is cut only where the tile has no room for one more line. A listed name is cut only
 * where neither its row nor its list has room for one more line.
 * On a phone such a tile is that sentence and no card: a line, whole, inside its tile.
 */

/* The widths read: a phone, each column count, and 904 and 1480, where eight and twelve columns
   draw their smallest tile. `FIT_SWEEP=from:to:step` reads every window width of that range
   instead: how the tiles' thresholds are measured. */
const SWEEP = process.env.FIT_SWEEP?.split(':').map(Number);
const WIDTHS = SWEEP
	? Array.from(
			{ length: Math.floor((SWEEP[1] - SWEEP[0]) / SWEEP[2]) + 1 },
			(_, at) => SWEEP[0] + at * SWEEP[2]
		)
	: [375, 480, 700, 904, 1024, 1210, 1280, 1480, 1600, 2286];
/* The widest window drawn as a phone: the shell's own rule. */
const PHONE = 767;
const PIXEL =
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

interface Fault {
	slot: string;
	size: string;
	what: string;
}

/* Runs in the page: every fault of every tile on the board. */
function faultsOnTheBoard(): { faults: Fault[]; board: number } {
	type Box = { l: number; t: number; r: number; b: number };
	const SLACK = 3;
	const faults: Fault[] = [];
	const meet = (a: Box, b: Box) =>
		Math.min(a.r, b.r) - Math.max(a.l, b.l) > SLACK &&
		Math.min(a.b, b.b) - Math.max(a.t, b.t) > SLACK;
	const boxOf = (rect: DOMRect): Box => ({
		l: rect.left,
		t: rect.top,
		r: rect.right,
		b: rect.bottom
	});
	const unseen = (element: Element, tile: Element) => {
		for (let at: Element | null = element; at && at !== tile.parentElement; at = at.parentElement) {
			const style = getComputedStyle(at);
			if (style.visibility === 'hidden' || Number(style.opacity) === 0) return true;
		}
		return false;
	};
	const blockOf = (element: Element) => {
		let at: Element = element;
		while (at.parentElement && ['inline', 'contents'].includes(getComputedStyle(at).display))
			at = at.parentElement;
		return at;
	};
	/* The box as drawn: cut to every clipping box it is inside, or null where none of it shows. */
	const shown = (raw: Box, from: Element, tile: Element): { box: Box; cut: boolean } | null => {
		let box = { ...raw };
		let cut = false;
		// A box placed absolutely is clipped by its containing block and what holds that, only.
		let holder: Element | null = null;
		for (let at: Element | null = from; at && at !== tile; at = at.parentElement) {
			const style = getComputedStyle(at);
			const skipped = holder !== null && at !== holder;
			if (holder === at) holder = null;
			if (style.position === 'absolute' && !holder) {
				holder = at.parentElement;
				while (holder && holder !== tile && getComputedStyle(holder).position === 'static')
					holder = holder.parentElement;
			}
			if (skipped || (style.overflowX === 'visible' && style.overflowY === 'visible')) continue;
			const outer = at.getBoundingClientRect();
			const clip = {
				l: outer.left + at.clientLeft,
				t: outer.top + at.clientTop,
				r: outer.left + at.clientLeft + at.clientWidth,
				b: outer.top + at.clientTop + at.clientHeight
			};
			const inside = {
				l: Math.max(box.l, clip.l),
				t: Math.max(box.t, clip.t),
				r: Math.min(box.r, clip.r),
				b: Math.min(box.b, clip.b)
			};
			if (inside.r - inside.l < 1 || inside.b - inside.t < 1) return null;
			const truncates =
				style.textOverflow === 'ellipsis' ||
				(style.webkitLineClamp !== '' && style.webkitLineClamp !== 'none');
			const across = inside.l > box.l + 1 || inside.r < box.r - 1;
			const down = inside.t > box.t + 1 || inside.b < box.b - 1;
			if (down || (across && !truncates)) cut = true;
			box = inside;
		}
		return { box, cut };
	};

	for (const tile of document.querySelectorAll('li.tile')) {
		const slot = (tile as HTMLElement).dataset.slot ?? '?';
		const rect = tile.getBoundingClientRect();
		const design = tile.querySelector('article')?.dataset.design ?? '-';
		const size = `${(tile as HTMLElement).dataset.shape} ${design} ${Math.round(rect.width)}x${Math.round(rect.height)}`;
		const fault = (what: string) => faults.push({ slot, size, what });
		const lines: { box: Box; group: Element; owner: Element; art: boolean }[] = [];
		const walker = document.createTreeWalker(tile, NodeFilter.SHOW_TEXT);
		const cut = new Set<string>();
		for (let node = walker.nextNode(); node; node = walker.nextNode()) {
			const owner = node.parentElement;
			if (!owner || !(node.textContent ?? '').trim()) continue;
			if (owner.closest('.open, [role="tooltip"]') || unseen(owner, tile)) continue;
			const style = getComputedStyle(owner);
			const font = parseFloat(style.fontSize);
			const tall = style.lineHeight === 'normal' ? font * 1.2 : parseFloat(style.lineHeight);
			const range = document.createRange();
			range.selectNodeContents(node);
			for (const raw of range.getClientRects()) {
				if (raw.width < 1 || raw.height < 1) continue;
				const box = boxOf(raw);
				const trim = Math.max(0, (box.b - box.t - tall) / 2);
				box.t += trim;
				box.b -= trim;
				const drawn = shown(box, owner, tile);
				if (!drawn) continue;
				if (drawn.cut)
					cut.add(
						`${owner.className.toString().split(' ')[0] || owner.tagName}"${(node.textContent ?? '').trim().slice(0, 14)}"`
					);
				if (owner.closest('.avatar')) continue;
				lines.push({ box: drawn.box, group: blockOf(owner), owner, art: !!owner.closest('.art') });
			}
		}
		for (const name of cut) fault(`cut ${name}`);
		const says = tile.querySelector('.says');
		if (says) {
			if (says.scrollWidth > says.clientWidth + 1 || says.scrollHeight > says.clientHeight + 1)
				fault('its line cut');
			const out = ({ box }: { box: Box }) =>
				box.l < rect.left - 1 ||
				box.t < rect.top - 1 ||
				box.r > rect.right + 1 ||
				box.b > rect.bottom + 1;
			if (lines.some(out)) fault('its line past the edge of its tile');
		}
		const over = new Set<string>();
		for (let i = 0; i < lines.length; i += 1)
			for (let j = i + 1; j < lines.length; j += 1) {
				const [a, b] = [lines[i], lines[j]];
				if (a.group === b.group || a.group.contains(b.group) || b.group.contains(a.group)) continue;
				if (!meet(a.box, b.box)) continue;
				const name = (one: Element) => one.className.toString().split(' ')[0] || one.tagName;
				over.add(`${name(a.owner)}/${name(b.owner)}`);
			}
		for (const pair of over) fault(`over ${pair}`);

		const card = tile.querySelector('article');
		const art = tile.querySelector('.art');
		let painted = 0;
		if (art && card?.dataset.design !== 'picture') {
			const marks = [...art.querySelectorAll('*')].filter((one) => {
				if (unseen(one, tile)) return false;
				const style = getComputedStyle(one);
				const ground =
					style.backgroundColor !== 'rgba(0, 0, 0, 0)' || style.backgroundImage !== 'none';
				return ground || ['IMG', 'svg', 'CANVAS'].includes(one.tagName);
			});
			for (const mark of marks) {
				const drawn = shown(boxOf(mark.getBoundingClientRect()), mark, tile);
				if (!drawn) continue;
				painted += 1;
				if (lines.some((one) => !one.art && meet(one.box, drawn.box))) {
					fault('words under the drawing');
					break;
				}
			}
		} else if (art) painted = 1;
		if (lines.length === 0 && painted === 0) fault('blank');
		const alone = tile.querySelector<HTMLElement>('.card:not(.pictured) > .words.quiet .said');
		if (alone && !tile.querySelector('.context') && alone.scrollHeight > alone.clientHeight + 1) {
			const spare = [alone.closest('.card')!, alone.closest('.words')!].map(
				(one) => one.getBoundingClientRect().height
			);
			if (!alone.querySelector('.named')) fault('its only sentence cut');
			else if (spare[0] - spare[1] >= parseFloat(getComputedStyle(alone).lineHeight)) {
				fault('its only sentence cut with room under it');
			}
		}
		for (const list of tile.querySelectorAll('.ranked-list ol, ol.shares')) {
			const rows = [...list.children].filter((one) => {
				const drawn = shown(boxOf(one.getBoundingClientRect()), one, tile);
				return drawn !== null && !unseen(one, tile);
			});
			const foot = Math.max(0, ...rows.map((one) => one.getBoundingClientRect().bottom));
			const under = list.getBoundingClientRect().bottom - foot;
			for (const row of rows) {
				const name = row.querySelector<HTMLElement>('.name');
				if (!name) continue;
				const whole =
					name.scrollWidth <= name.clientWidth + 1 && name.scrollHeight <= name.clientHeight + 1;
				if (whole) continue;
				const style = getComputedStyle(row);
				const inside =
					row.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
				const line = parseFloat(getComputedStyle(name).lineHeight);
				const spare = Math.max(under, inside - name.getBoundingClientRect().height);
				if (spare + 1 >= line)
					fault(`a listed name cut with room for it "${(name.textContent ?? '').trim()}"`);
			}
		}
		const label = tile.querySelector<HTMLElement>('.number .label');
		if ((tile as HTMLElement).dataset.shape === '1x1' && label && !unseen(label, tile)) {
			if (label.scrollWidth > label.clientWidth + 1 || label.scrollHeight > label.clientHeight + 1)
				fault(`its label cut "${(label.textContent ?? '').trim()}"`);
		}
		for (const part of ['.headline', '.number .count']) {
			const element = tile.querySelector(part);
			if (element && !lines.some((one) => element.contains(one.owner))) fault(`no ${part}`);
		}
	}

	const board = Math.round(document.querySelector('.board')?.getBoundingClientRect().width ?? 0);
	return { faults, board };
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	const picture = Buffer.from(PIXEL, 'base64');
	await page.route(/\/api\/(people|sites|photo-sets|assets)\/[^/]+\/(cover|thumb)/, (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: picture })
	);
	await page.route(/\/api\/(people|assets)\/[^/]+\/missing/, (route) =>
		route.fulfill({ status: 404 })
	);
	await page.route('**/api/insights/recaps', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ recaps: [], announced: null })
		})
	);
});

for (const { name, answer } of ANSWERS) {
	test(`every ${name} tile fits its room at every width`, async ({ page }) => {
		await page.route('**/api/insights?*', (route) =>
			route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(answer) })
		);
		await page.setViewportSize({ width: WIDTHS[0], height: 1400 });
		await page.goto(`/insights?period=${answer.period}`);
		const found: string[] = [];
		for (const width of WIDTHS) {
			await page.setViewportSize({ width, height: 1400 });
			await expect(page.locator('li.tile').first()).toBeVisible();
			/* Every tile is its card, or its line on a phone; every card's second beat landed and every
			   figure counted to its end. Asked at each width: a line becomes a card on the way up. */
			await expect
				.poll(() =>
					page.evaluate(
						(phone) =>
							[...document.querySelectorAll('li.tile')].every((one) =>
								one.querySelector(phone ? 'article, .says' : 'article')
							) &&
							[...document.querySelectorAll('li.tile article')].every(
								(one) => one.getAttribute('data-built') === 'true'
							) &&
							[...document.querySelectorAll('li.tile .value')].every(
								(one) => one.querySelector('.count')?.textContent === one.getAttribute('data-final')
							),
						width <= PHONE
					)
				)
				.toBe(true);
			await page.evaluate(async () => {
				await document.fonts.ready;
				for (let frame = 0; frame < 3; frame += 1)
					await new Promise((done) => requestAnimationFrame(done));
				// The tiles' arrival is a transition: measured mid-way, a tile reads as cut.
				const running = document
					.getAnimations()
					.filter((one) => one.effect?.getComputedTiming().endTime !== Infinity);
				await Promise.all(running.map((one) => one.finished.catch(() => undefined)));
			});
			const { faults, board } = await page.evaluate(faultsOnTheBoard);
			const sideways = await page.evaluate(
				() => document.documentElement.scrollWidth > window.innerWidth
			);
			if (sideways) found.push(`${name} ${width}: the page scrolls sideways`);
			const bySlot = new Map<string, string[]>();
			for (const one of faults)
				bySlot.set(`${one.slot} ${one.size}`, [
					...(bySlot.get(`${one.slot} ${one.size}`) ?? []),
					one.what
				]);
			for (const [slot, what] of bySlot)
				found.push(`${name} ${width} (board ${board}): ${slot}: ${what.join(', ')}`);
		}
		if (found.length > 0) console.log(`${name}: ${found.length} faulty tiles\n${found.join('\n')}`);
		expect(found).toEqual([]);
	});
}
