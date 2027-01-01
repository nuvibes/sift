import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import Tile from './Tile.svelte';
import { GREYED } from '$lib/tips/greyed';
import tileSource from './Tile.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { heldStates } from '$lib/design/testing-states';
import codepoints from '$lib/generated/icon-codepoints.json';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import {
	ALWAYS,
	GONE_SAYS,
	HIDDEN_MARK,
	ON_HOVER,
	ON_HOVER_CLASS,
	tileMarks,
	VIEWS_MARK
} from '$lib/grid/tile-marks.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
});

type TileProps = Parameters<typeof Tile>[1];

function render(props: TileProps) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Tile, { target: host, props }) as Record<string, unknown>;
	flushSync();
	return host.querySelector('.tile') as HTMLButtonElement;
}

const ITEM = { id: 'asset-1', media_type: 'video', duration_ms: 95_000 };

describe('the size it was given', () => {
	it('is applied as a real width, not silently dropped', () => {
		const tile = render({ item: ITEM, width: 317, height: 200 });

		expect(tile.style.width).toBe('317px');
		expect(tile.style.height).toBe('200px');
	});
});

describe('opening it', () => {
	it('calls back with the id when clicked', () => {
		const onopen = vi.fn();
		const tile = render({ item: ITEM, width: 200, height: 200, onopen });

		tile.click();

		expect(onopen).toHaveBeenCalledWith('asset-1');
	});

	it('opens from the keyboard too', () => {
		const onopen = vi.fn();
		const tile = render({ item: ITEM, width: 200, height: 200, onopen });

		tile.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));

		expect(onopen).toHaveBeenCalledWith('asset-1');
	});

	it('is a real button, so it is reachable and announced without any of that being re-implemented', () => {
		const tile = render({ item: ITEM, width: 200, height: 200 });

		expect(tile.tagName).toBe('BUTTON');
	});
});

describe('what is drawn', () => {
	it('shows the still once there is one', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/api/assets/asset-1/thumb' });

		const image = host.querySelector('img');
		expect(image?.getAttribute('src')).toBe('/api/assets/asset-1/thumb');
	});

	it('shows a shimmer while the file is still being imported', () => {
		render({ item: ITEM, width: 200, height: 200, importing: true });

		expect(host.querySelector('.shimmer')).not.toBeNull();
		expect(host.querySelector('img')).toBeNull();
	});

	it('plays the clip only when it holds a slot', () => {
		const props = {
			item: ITEM,
			width: 200,
			height: 200,
			thumbSrc: '/thumb',
			previewSrc: 'blob:clip',
			playing: false
		};
		render(props);
		expect(host.querySelector('video'), 'a tile without a slot spawned a decoder').toBeNull();

		render({ ...props, playing: true });
		expect(host.querySelector('video')).not.toBeNull();
	});

	it('says how long it is, in the face used for machine facts', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb' });

		expect(host.querySelector('.duration')?.textContent).toBe('1:35');
	});

	it('says nothing about length when there is none to say', () => {
		render({ item: { id: 'a', media_type: 'image' }, width: 200, height: 200, thumbSrc: '/t' });

		expect(host.querySelector('.duration')).toBeNull();
	});

	it('refuses to time a photograph, even one the library thinks has a length', () => {
		render({
			item: { id: 'a', media_type: 'image', duration_ms: 40 },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		expect(host.querySelector('.duration')).toBeNull();
	});

	it('names a GIF instead of timing it', () => {
		render({
			item: { id: 'a', media_type: 'gif', duration_ms: 2040 },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		expect(host.querySelector('.duration')?.textContent).toBe('GIF');
	});

	it('says GIF even for one the library has no length for at all', () => {
		render({
			item: { id: 'a', media_type: 'gif' },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		expect(host.querySelector('.duration')?.textContent).toBe('GIF');
	});
});

describe('the resume bar', () => {
	it('is not drawn for a file with no saved position', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/t' });

		expect(host.querySelector('.progress')).toBeNull();
	});

	it('is drawn, filled to the saved position, when there is one', () => {
		render({
			item: { ...ITEM, resume_ms: 19_000 },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		const fill = host.querySelector('.progress-fill') as HTMLElement;
		expect(fill).not.toBeNull();
		expect(fill.style.inlineSize).toBe('20%');
	});

	it('cannot draw past the end of its own track', () => {
		render({
			item: { ...ITEM, resume_ms: 200_000 },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		expect((host.querySelector('.progress-fill') as HTMLElement).style.inlineSize).toBe('100%');
	});

	it('says nothing for a file whose length was never measured', () => {
		render({
			item: { id: 'a', media_type: 'video', resume_ms: 19_000 },
			width: 200,
			height: 200,
			thumbSrc: '/t'
		});

		expect(host.querySelector('.progress')).toBeNull();
	});
});

describe('a concealed tile', () => {
	const CONCEALED = { id: 'hidden-1', media_type: '', concealed: true };

	it('draws no picture at all', () => {
		render({ item: CONCEALED, width: 200, height: 200, thumbSrc: '/api/assets/hidden-1/thumb' });

		expect(host.querySelector('img')).toBeNull();
		expect(host.querySelector('video')).toBeNull();
		expect(host.querySelector('.withheld')).not.toBeNull();
	});

	it('is the withheld face, with the glyph sharp on top of it', () => {
		render({ item: CONCEALED, width: 200, height: 200 });

		const veil = host.querySelector('.withheld');
		expect(veil).not.toBeNull();
		expect(veil?.querySelector('.icon')).not.toBeNull();
		expect(host.querySelector('.flat')).toBeNull();
	});

	it('cannot be opened', () => {
		const onopen = vi.fn();
		const tile = render({ item: CONCEALED, width: 200, height: 200, onopen });

		tile.click();
		tile.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));

		expect(onopen).not.toHaveBeenCalled();
	});

	it('says nothing about what it is', () => {
		render({ item: CONCEALED, width: 200, height: 200 });

		expect(host.textContent).not.toContain('hidden-1');
		expect(host.querySelector('.duration')).toBeNull();
	});

	it('says why it does not open, when hovered', async () => {
		const tile = render({ item: CONCEALED, width: 200, height: 200 });

		expect(tile.disabled).toBe(true);
		host.querySelector('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		const bubble = await vi.waitFor(() => {
			flushSync();
			const found = document.querySelector<HTMLElement>('[role="tooltip"]');
			if (!found) throw new Error('no hint yet');
			return found;
		});
		expect(bubble.querySelector('.heading')?.textContent).toBe('Hidden');
		expect(bubble.textContent).toContain(GREYED.fileHidden);
		expect(bubble.textContent).not.toContain('hidden-1');
	});

	it('wears no hint while it can be opened', () => {
		render({ item: ITEM, width: 200, height: 200 });

		expect(host.querySelector('.tile-frame > .tile')).not.toBeNull();
		expect(host.querySelector('.tile-frame > .wrap')).toBeNull();
	});
});

describe('the mark for a file whose bytes have gone', () => {
	const GONE = { id: 'gone-1', media_type: 'video', unreachable: true, hidden: true };

	it('is its own glyph, and not the one hidden wears', () => {
		render({ item: GONE, width: 200, height: 200, thumbSrc: '/api/assets/gone-1/thumb' });

		const gone = host.querySelector('.mark.gone .icon');
		const hidden = host.querySelector('.mark.vaulted .icon');
		expect(gone, 'the gone mark was not drawn at all').not.toBeNull();
		expect(hidden, 'the hidden mark was not drawn beside it').not.toBeNull();
		expect(gone?.textContent, 'the gone mark drew the crossed-out eye').not.toBe(
			hidden?.textContent
		);
	});

	it('is drawn on a file that never got a thumbnail, which is the tile that needs it most', () => {
		render({ item: GONE, width: 200, height: 200, placeholder: 'Not here' });

		const gone = host.querySelector('.mark.gone .icon');
		expect(gone, 'the gone mark was not drawn on a tile with no still').not.toBeNull();
		expect(gone?.textContent).toBe(String.fromCodePoint(parseInt(codepoints.unknown_document, 16)));
		expect(host.querySelector('.mark.vaulted .icon')).not.toBeNull();
	});

	it('is still withheld from a tile that is not being shown at all', () => {
		render({ item: { ...GONE, concealed: true }, width: 200, height: 200 });

		expect(host.querySelector('.marks')).toBeNull();
	});

	it('is withheld from one that is still arriving', () => {
		render({ item: GONE, width: 200, height: 200, importing: true });

		expect(host.querySelector('.marks')).toBeNull();
	});

	it('draws a glyph the shipped font actually carries', () => {
		render({ item: GONE, width: 200, height: 200, thumbSrc: '/api/assets/gone-1/thumb' });

		const gone = host.querySelector('.mark.gone .icon');
		expect(gone?.textContent).toBe(String.fromCodePoint(parseInt(codepoints.unknown_document, 16)));
		expect(gone?.textContent, 'a name the icon font does not know draws nothing').not.toBe('');
	});
});

describe('where the mark for a file that has gone sits', () => {
	const GONE = { id: 'gone-1', media_type: 'video', duration_ms: 95_000, unreachable: true };
	const THUMB = '/api/assets/gone-1/thumb';

	afterEach(() => removeStyles());

	it('is the middle of the picture, over all of it, and never the corner row', () => {
		const item = { ...GONE, hidden: true, views: 3 };
		const tile = render({ item, width: 200, height: 200, thumbSrc: THUMB });

		const layer = tile.querySelector('.centre-mark') as HTMLElement;
		expect(layer.querySelector('.mark.gone')).not.toBeNull();
		expect(host.querySelectorAll('.mark.gone')).toHaveLength(1);
		expect(host.querySelector('.marks .gone')).toBeNull();
		expect(host.querySelectorAll('.marks .mark')).toHaveLength(2);
		applyStyles(tileSource, layer);
		const style = getComputedStyle(layer);
		expect(style.position).toBe('absolute');
		expect(style.inset).toBe('0px');
		expect(style.placeItems).toBe('center');
	});

	it('draws no empty corner row when it is the only mark', () => {
		render({ item: GONE, width: 200, height: 200, thumbSrc: THUMB });

		expect(host.querySelector('.marks')).toBeNull();
	});

	it('opens the file when pressed, as the rest of the picture does', () => {
		const onopen = vi.fn();
		render({ item: GONE, width: 200, height: 200, thumbSrc: THUMB, onopen });

		(host.querySelector('.mark.gone') as HTMLElement).click();

		expect(onopen).toHaveBeenCalledWith('gone-1');
	});

	it('has a name on a picture, and leaves it to the words where the tile has them', () => {
		render({ item: GONE, width: 200, height: 200, thumbSrc: THUMB });
		expect(host.querySelector('.mark.gone .icon')?.getAttribute('aria-label')).toBe(GONE_SAYS);

		unmount(mounted as Record<string, unknown>);
		host.remove();
		render({ item: GONE, width: 200, height: 200, placeholder: GONE_SAYS });
		expect(host.querySelectorAll(`[aria-label="${GONE_SAYS}"]`)).toHaveLength(1);
	});

	it('says so by itself on a wall that calls every file with no picture importing', () => {
		render({ item: GONE, width: 200, height: 200, importing: true });

		expect(host.querySelector('.shimmer-label')?.textContent).toBe(GONE_SAYS);
		expect(host.querySelector('[aria-label="Importing"]')).toBeNull();
		expect(host.querySelector('.mark.gone')).not.toBeNull();
	});

	it('stands clear of the words of a tile with no picture', () => {
		render({ item: GONE, width: 200, height: 200, placeholder: GONE_SAYS, reason: 'Unread' });

		const words = host.querySelector('.shimmer-label') as HTMLElement;
		expect(words.textContent).toBe(GONE_SAYS);
		applyStyles(tileSource, words);
		expect(getComputedStyle(words).gridRow).toMatch(/^2/);
		expect(getComputedStyle(words).marginBlockStart).toContain('--centre-size');
	});

	it('leaves the words of any other tile in the middle', () => {
		render({ item: ITEM, width: 200, height: 200, placeholder: 'Not read yet' });

		expect(host.querySelector('.flat.beneath')).toBeNull();
	});

	it('gives the middle up to the pick of a swap', () => {
		for (const pick of [{ swapPicked: true }, { swapRefused: true }]) {
			const tile = render({ item: GONE, width: 200, height: 200, thumbSrc: THUMB, ...pick });
			const layer = tile.querySelector('.centre-mark') as HTMLElement;
			applyStyles(tileSource, layer);
			expect(host.querySelector('.pick')).not.toBeNull();
			expect(getComputedStyle(layer).placeItems).toBe('start center');
			removeStyles();
			unmount(mounted as Record<string, unknown>);
			mounted = null;
			host.remove();
		}
	});
});

describe('the extension points other features build on', () => {
	it('draws whatever was put in the controls slot, and tells it which asset it is', () => {
		const controls = createRawSnippet<[string]>((id) => ({
			render: () => `<span class="planted">${id()}</span>`
		}));

		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb', controls });

		expect(host.querySelector('.planted')?.textContent).toBe('asset-1');
	});

	it('reports hover, so the grid can decide what plays', () => {
		const onhover = vi.fn();
		const tile = render({ item: ITEM, width: 200, height: 200, thumbSrc: '/t', onhover });

		tile.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
		expect(onhover).toHaveBeenCalledWith('asset-1', true);

		tile.dispatchEvent(new PointerEvent('pointerleave', { bubbles: false }));
		expect(onhover).toHaveBeenCalledWith('asset-1', false);
	});

	it('reports a mouse and a pen, and never a finger: a finger does not hover', () => {
		const onhover = vi.fn();
		const tile = render({ item: ITEM, width: 200, height: 200, thumbSrc: '/t', onhover });

		tile.dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'touch' }));
		tile.dispatchEvent(new PointerEvent('pointerleave', { pointerType: 'touch' }));
		expect(onhover).not.toHaveBeenCalled();

		tile.dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'mouse' }));
		tile.dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'pen' }));
		expect(onhover.mock.calls).toEqual([
			['asset-1', true],
			['asset-1', true]
		]);
	});

	it("opens on a finger's one press, whose enter starts nothing", () => {
		const onopen = vi.fn();
		const onhover = vi.fn();
		const tile = render({ item: ITEM, width: 200, height: 200, thumbSrc: '/t', onopen, onhover });

		for (const type of ['pointerover', 'pointerenter', 'pointerdown', 'pointerup'])
			tile.dispatchEvent(new PointerEvent(type, { pointerType: 'touch', bubbles: false }));
		tile.click();

		expect(onhover).not.toHaveBeenCalled();
		expect(onopen).toHaveBeenCalledTimes(1);
	});
});

describe('a tile with no still', () => {
	it('says it is importing, because in the grid that is what it means', () => {
		const tile = render({ item: ITEM, width: 200, height: 140 });

		expect(tile.querySelector('[aria-label="Importing"]')).not.toBeNull();
	});

	it('but says what it really is when the still is never coming', () => {
		const tile = render({
			item: ITEM,
			width: 200,
			height: 140,
			placeholder: 'Deleted file, no preview'
		});

		expect(tile.querySelector('[aria-label="Deleted file, no preview"]')).not.toBeNull();
		expect(tile.querySelector('[aria-label="Importing"]')).toBeNull();
	});

	it('and a real still beats both', () => {
		const tile = render({
			item: ITEM,
			width: 200,
			height: 140,
			thumbSrc: '/api/assets/x/thumb',
			placeholder: 'no preview'
		});

		expect(tile.querySelector('img')).not.toBeNull();
		expect(tile.querySelector('[aria-label="no preview"]')).toBeNull();
	});
});

describe('a still that was promised and did not arrive', () => {
	it('says so, rather than leaving the browser to draw a torn page', () => {
		const tile = render({ item: ITEM, width: 200, height: 140, thumbSrc: '/api/assets/x/thumb' });

		tile.querySelector('img')?.dispatchEvent(new Event('error'));
		flushSync();

		expect(tile.querySelector('img')).toBeNull();
		expect(tile.querySelector('[aria-label="No preview"]')).not.toBeNull();
		expect(tile.querySelector('[aria-label="Importing"]')).toBeNull();
	});

	it('and forgets it when the same tile is given a different asset', () => {
		const props = $state({ item: ITEM, width: 200, height: 140, thumbSrc: '/api/assets/x/thumb' });
		const tile = render(props);

		tile.querySelector('img')?.dispatchEvent(new Event('error'));
		flushSync();
		expect(tile.querySelector('img')).toBeNull();

		props.thumbSrc = '/api/assets/y/thumb';
		flushSync();

		expect(tile.querySelector('img')?.getAttribute('src')).toBe('/api/assets/y/thumb');
	});
});

describe('a tile picked for a swap', () => {
	it('wears the one pick look with the swap mark, not the selection ring', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb', swapPicked: true });
		const pick = host.querySelector('.pick') as HTMLElement | null;
		expect(pick?.dataset.purpose).toBe('swap');
		expect(pick?.getAttribute('aria-hidden')).toBe('true');
		expect(host.querySelector('.ring')).toBeNull();
		expect(tileSource).toMatch(
			/\.tile-frame \{[^}]*--pick-radius: var\(--tile-radius\);[^}]*--pick-layer: 3;/
		);
	});

	it('and one not picked for it draws none', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb' });
		expect(host.querySelector('.pick')).toBeNull();
	});
});

describe('a tile that has been picked', () => {
	it('says so, rather than leaving the count in the bar to say it', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb', picked: true });

		const tile = host.querySelector('.tile') as HTMLElement;
		expect(tile.className).toContain('picked');
		expect(tile.getAttribute('aria-pressed')).toBe('true');
	});

	it('and an unpicked one says nothing at all', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb' });

		const tile = host.querySelector('.tile') as HTMLElement;
		expect(tile.className).not.toContain('picked');
		expect(tile.getAttribute('aria-pressed')).toBeNull();
	});
});

describe('the ring that says a tile is picked', () => {
	it('is drawn over the tile rather than on it', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb', picked: true });

		const ring = host.querySelector('.ring');
		expect(ring).not.toBeNull();
		expect(ring?.parentElement?.className).toContain('tile-frame');
	});

	it('and there is no ring at all when nothing is picked', () => {
		render({ item: ITEM, width: 200, height: 200, thumbSrc: '/thumb' });

		expect(host.querySelector('.ring')).toBeNull();
	});
});

describe('the O counter on a tile', () => {
	it('draws the drop and the number where the count is above nought', () => {
		render({ item: { ...ITEM, o_count: 3 }, width: 200, height: 120 });

		const mark = host.querySelector('.marks .seen .tally');
		expect(mark?.textContent).toBe('3');
	});

	it('says nothing at all at nought, which is most of a library', () => {
		render({ item: { ...ITEM, o_count: 0 }, width: 200, height: 120 });

		expect(host.querySelector('.marks')?.textContent ?? '').not.toContain('0');
	});
});

describe('the smallest tile keeps the one mark nobody chose', () => {
	it('hides the contents of the row rather than the row, and spares the gone mark', () => {
		const css = readFileSync(resolve('src/lib/components/Tile.svelte'), 'utf8');
		const rule = css.match(/@container \(max-height: 140px\) \{([\s\S]*?)\n\t\}/);

		expect(rule, 'the smallest-size rule is gone; this test is about what it hides').not.toBeNull();
		expect(rule?.[1]).toMatch(/\.marks > \*/);
		expect(rule?.[1]).not.toMatch(/\.marks\s*\{/);
		expect(rule?.[1]).not.toContain('centre-mark');
	});
});

describe('the marks at rest come first', () => {
	afterEach(() => tileMarks.forget());

	const marksIn = () => [...host.querySelectorAll('.marks .mark')];

	it('puts an always-drawn Hidden mark ahead of a views count waiting for the hover', () => {
		tileMarks.follow({ [VIEWS_MARK]: ON_HOVER, [HIDDEN_MARK]: ALWAYS });
		render({ item: { ...ITEM, views: 4, hidden: true }, width: 200, height: 120 });

		const marks = marksIn();
		expect(marks).toHaveLength(2);
		expect(marks[0].classList.contains('vaulted'), 'the resting mark sat behind a hole').toBe(true);
		expect(marks[1].classList.contains(ON_HOVER_CLASS)).toBe(true);
	});

	it('keeps the fixed order when both are drawn the same way', () => {
		tileMarks.follow({ [VIEWS_MARK]: ALWAYS, [HIDDEN_MARK]: ALWAYS });
		render({ item: { ...ITEM, views: 4, hidden: true }, width: 200, height: 120 });

		const marks = marksIn();
		expect(marks[0].classList.contains('seen')).toBe(true);
		expect(marks[1].classList.contains('vaulted')).toBe(true);
	});
});

describe('hover and selected on a tile', () => {
	const HOVERS = /\t@media \(hover: hover\) \{\n([\s\S]*?)\n\t\}\n/;
	const held = heldStates(tileSource.replace(HOVERS, '$1\n'));

	afterEach(() => removeStyles());

	it('lifts under the pointer with a shadow and no ring', () => {
		const tile = render({ item: ITEM, width: 200, height: 150, thumbSrc: '/thumb' });
		applyStyles(held, tile);
		(host.querySelector('.tile-frame') as HTMLElement).setAttribute('data-hover', '');

		expect(getComputedStyle(tile).boxShadow).toBe('var(--elev-tile-lift)');
	});

	it('keeps every hover rule for a pointer that hovers, the reveal of a waiting mark too', () => {
		const style = tileSource.slice(tileSource.indexOf('<style>'));
		const block = HOVERS.exec(style)?.[1] ?? '';
		const outside = style.replace(HOVERS, '');
		expect(block.match(/:hover/g)?.length).toBe(4);
		const left = outside
			.replace(/\/\*[\s\S]*?\*\//g, '')
			.split('}')
			.filter((rule) => rule.includes(':hover'));
		expect(left).toHaveLength(1);
		expect(left[0]).toContain("data-motion='reduce'");

		const app = readFileSync(resolve(__dirname, '../../app.css'), 'utf8');
		expect(app).toMatch(
			/@media \(hover: hover\) \{\s*\.tile-frame:hover \.tile-mark-on-hover \{\s*opacity: 1;\s*pointer-events: auto;/
		);
		expect(app).toMatch(
			/@media \(hover: none\) \{\s*\.tile-mark-on-hover \{\s*opacity: 1;\s*pointer-events: auto;/
		);
		expect(app.replace(/@media \(hover: hover\) \{[\s\S]*?\n\}\n/g, '')).not.toMatch(
			/\.tile-frame:hover \.tile-mark-on-hover/
		);
	});

	it('takes its focus as a ring drawn over the picture, which an outline sat under', () => {
		const rules = tileSource;
		const at = rules.indexOf('.tile:focus-visible::after');
		expect(at, 'no focus overlay on the tile').toBeGreaterThan(-1);
		const block = rules.slice(at, rules.indexOf('}', at));
		expect(block).toContain('box-shadow: var(--focus-ring)');
		expect(block).toContain('z-index');
		expect(rules).not.toMatch(/\.tile:focus-visible\s*\{[^}]*outline:/);
	});

	it('when picked, wears the selected ring and a tick, and an unpicked one wears neither', () => {
		render({ item: ITEM, width: 200, height: 150, thumbSrc: '/thumb', picked: true });
		const ring = host.querySelector('.ring') as HTMLElement;
		applyStyles(held, ring);

		expect(getComputedStyle(ring).boxShadow).toBe('var(--selected-ring)');
		expect(host.querySelector('.tile-frame > .selected-check')).not.toBeNull();

		unmount(mounted as Record<string, unknown>);
		mounted = null;
		host.remove();
		render({ item: ITEM, width: 200, height: 150, thumbSrc: '/thumb' });
		expect(host.querySelector('.selected-check')).toBeNull();
	});
});

describe('what a screen reader says of it', () => {
	const NAMED = { ...ITEM, original_filename: 'harbor at dusk.mp4' };
	const says = (props: Partial<TileProps>) =>
		render({ item: NAMED, width: 200, height: 200, ...props }).getAttribute('aria-label');

	it('is the file, and how long it is', () => {
		expect(says({ thumbSrc: '/still.jpg' })).toBe('harbor at dusk.mp4, 1:35');
	});

	it('is the file, and why it has no picture', () => {
		expect(says({})).toBe('harbor at dusk.mp4, Importing\u2026');
		unmount(mounted!);
		mounted = null;
		host.remove();
		expect(says({ placeholder: 'Nothing to show' })).toBe('harbor at dusk.mp4, Nothing to show');
	});

	it('says once that Sift cannot reach the file', () => {
		const item = { ...NAMED, unreachable: true };
		expect(says({ item, thumbSrc: '/still.jpg' })).toBe(`harbor at dusk.mp4, 1:35, ${GONE_SAYS}`);
		unmount(mounted!);
		mounted = null;
		host.remove();
		expect(says({ item })).toBe(`harbor at dusk.mp4, ${GONE_SAYS}`);
	});

	it('is the kind of file where this viewer is not told its name', () => {
		const item = { id: 'asset-1', media_type: 'image', original_filename: null };
		expect(says({ item, thumbSrc: '/still.jpg' })).toBe('Photo');
	});
});
