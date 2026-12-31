/*
 * A finger's reach at a phone's width, held at each primitive's one declaration.
 *
 * Every target on a phone is a finger's size (`--touch-target`, 48px there). A box or a press in a row
 * is DRAWN that size: the row control height is raised in the phone block, and every field,
 * chooser and row press is built from it. A small press inside a card, a strip or a dense row
 * keeps its glyph and grows its REACH instead: an invisible ring of the element's own, drawn by
 * `::after`, reaching only as far as the element falls short. Every menu, chooser and panel that
 * floats beside its trigger on a desktop opens as a sheet from the foot of a phone's screen.
 *
 * Most of this is CSS, which jsdom does not lay out, so most of these read the rule out of the
 * file that owns it; the two that are behaviour (the pager's readout while loading, a drawer
 * beside the page) are mounted.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { readFileSync } from 'node:fs';
import pressable from './Pressable.svelte?raw';
import button from './Button.svelte?raw';
import chip from './Chip.svelte?raw';
import sharingMark from './SharingMark.svelte?raw';
import toaster from './Toaster.svelte?raw';
import heart from './Heart.svelte?raw';
import ratingChip from './RatingChip.svelte?raw';
import sectionHeading from './SectionHeading.svelte?raw';
import tabs from './Tabs.svelte?raw';
import pager from './Pager.svelte?raw';
import select from './Select.svelte?raw';
import popover from './Popover.svelte?raw';
import numberInput from './NumberInput.svelte?raw';
import contextMenuItem from './ContextMenuItem.svelte?raw';
import pickMenu from './PickMenu.svelte?raw';
import shell from '$lib/settings-ui/SettingsShell.svelte?raw';
import modal from '$lib/components/SettingsModal.svelte?raw';
import dataRow from './DataRow.svelte?raw';
import backButton from './BackButton.svelte?raw';
import narrowBox from './NarrowBox.svelte?raw';
import passwordInput from './PasswordInput.svelte?raw';
import slider from './Slider.svelte?raw';
import scrubber from '$lib/components/player/Scrubber.svelte?raw';
import assetView from '$lib/components/AssetView.svelte?raw';
import pickDialog from './PickDialog.svelte?raw';
import ratingChoices from './RatingChoices.svelte?raw';
import formCard from './FormCard.svelte?raw';
import tooltip from './Tooltip.svelte?raw';
import settingLink from './SettingLink.svelte?raw';
import assetLink from './AssetLink.svelte?raw';
import historySentence from './HistorySentence.svelte?raw';
import moreAbout from './MoreAbout.svelte?raw';
import fold from './Fold.svelte?raw';
import shareDialog from '$lib/components/ShareDialog.svelte?raw';
import copyable from '$lib/components/record/Copyable.svelte?raw';
import recordValue from '$lib/components/record/RecordValue.svelte?raw';
import documentation from '$lib/settings-ui/Documentation.svelte?raw';
import rankedList from '$lib/components/charts/RankedList.svelte?raw';
import sectionIndex from '$lib/components/charts/SectionIndex.svelte?raw';
import figuresTable from '$lib/components/charts/FiguresTable.svelte?raw';
import pathSteps from '$lib/components/insights/PathSteps.svelte?raw';
import Pager from './Pager.svelte';
import DrawerProbe from './DrawerProbe.test.svelte';
import { phoneWidth, SIDEWAYS_PHONE } from './phone-width.svelte';

/* Read off the disk: a stylesheet imported `?raw` comes back empty under the test runner. */
const appCss = readFileSync('src/app.css', 'utf8');
const PHONE =
	'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
const RING = 'min(0px, calc((100% - var(--touch-target)) / 2))';

/** What follows each phone block's opening, up to the next media query: the rules a phone adds. */
function phoneRules(source: string): string {
	const at = source.indexOf('<style>');
	const style = at === -1 ? source : source.slice(at);
	return style
		.split(PHONE)
		.slice(1)
		.map((block) => block.split('@media')[0])
		.join('\n');
}

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

describe('a box and a row press at a phone width', () => {
	it('raise the row control height to a finger, and leave the small one to its reach', () => {
		const phone = phoneRules(appCss);
		expect(phone).toMatch(/--control-height: var\(--touch-target\);/);
		expect(phone).not.toMatch(/--control-height-sm: var\(--touch-target\)/);
	});

	it('draw every field at the control height, not a number of its own', () => {
		const at = appCss.indexOf(
			"input:not([type='range'], [type='checkbox'], [type='radio'], [type='file'], [type='hidden']),\ntextarea,\nselect {"
		);
		expect(at).toBeGreaterThan(-1);
		const rule = appCss.slice(at, appCss.indexOf('}', at));
		expect(rule).toMatch(/block-size: var\(--control-height\);/);
	});

	it('set every field at the phone size, whatever component dresses it', () => {
		const phone = phoneRules(appCss);
		expect(phone).toMatch(
			/input:where\(\s*:not\(\[type='range'\][^)]*\)\s*\),\s*textarea,\s*select \{\s*font-size: var\(--field-text-phone\) !important;/
		);
	});

	it('measure a number box by its words at the size the box draws them', () => {
		expect(phoneRules(numberInput)).toMatch(/\.sizer \{\s*font-size: var\(--field-text-phone\);/);
	});
});

describe("the phone's own sizes", () => {
	const phone = phoneRules(appCss);
	/* A phone on its side has two bars of its own, and nothing else. */
	const [upright, sideways] = appCss.split(`@media ${SIDEWAYS_PHONE}`);

	it.each([
		['--touch-target', '48px'],
		['--tab-bar-height', '60px'],
		['--text-h3', '600 0.9375rem/1.5 var(--font-display)'],
		['--text-body', '450 0.9375rem/1.5 var(--font-sans)'],
		['--text-body-sm', '450 0.84375rem/1.5 var(--font-sans)'],
		['--text-label', '500 0.75rem/1.35 var(--font-sans)'],
		['--text-micro', '600 0.6875rem/1.3 var(--font-sans)'],
		['--text-data', '450 0.84375rem/1.5 var(--font-sans)']
	])('set %s a step up, and leave the desktop its own', (token, value) => {
		const declared = [...upright.matchAll(new RegExp(`${token}: ([^;]+);`, 'g'))].map((m) => m[1]);
		expect(declared).toHaveLength(2);
		expect(declared[0]).not.toBe(value);
		expect(declared[1]).toBe(value);
		expect(phone).toContain(`${token}: ${value};`);
	});

	it('make the two bars a finger tall on its side, whatever they are upright', () => {
		for (const bar of ['--topbar-height', '--tab-bar-height'])
			expect(sideways).toMatch(new RegExp(`^[^}]*${bar}: var\\(--touch-target\\);`));
	});

	it('leave the display sizes alone', () => {
		expect(phone).not.toMatch(/--text-(figure|display|display-lg|h2):/);
	});
});

describe('a link that is words', () => {
	it.each([
		['AssetLink', assetLink],
		['SettingLink', settingLink],
		['HistorySentence', historySentence],
		['Documentation', documentation]
	])('%s takes the shared reach, its words standing over the rings beside it', (_name, source) => {
		expect(source).toMatch(/class="[^"]*\bword-link\b[^"]*"/);
		expect(source).toMatch(/<span>\{(?:@render children\(\)|piece\.text|text)\}<\/span>/);
	});

	it('stands over the rings inside its own block', () => {
		const phone = phoneRules(appCss);
		expect(phone).toMatch(/\.word-link > span \{\s*position: relative;\s*z-index: 1;/);
		expect(phone).toMatch(/:where\(:has\(> \.word-link\)\) \{\s*isolation: isolate;/);
	});

	it('is not under the ring of a word that acts on the line below, nor is another such word', () => {
		// Two on neighbouring lines stand 24px apart and each ring is 48px, so the lower one's lies
		// over the upper one's words unless every word stands over every ring.
		const phone = phoneRules(button);
		const at = phone.indexOf(':where(.quiet, .link) > .label {');
		expect(at).toBeGreaterThan(-1);
		const rule = phone.slice(at, phone.indexOf('}', at));
		expect(rule).toMatch(/position: relative;\s*z-index: 1;/);
	});

	it('has the room for its ring on the last line of the sharing list, which would cut it', () => {
		expect(phoneRules(shareDialog)).toMatch(
			/\.signin-off \{\s*padding-block-end: var\(--space-2\);/
		);
	});
});

describe("a finger's hold on a press at a phone width", () => {
	it.each([
		['Pressable', pressable, '.pressable {'],
		['Button', button, '.btn {'],
		['Tabs', tabs, ':where(.tab) {'],
		['RatingChoices', ratingChoices, '.choice {']
	])('selects none of the words of %s', (_name, source, selector) => {
		const phone = phoneRules(source);
		const at = phone.indexOf(selector);
		expect(at).toBeGreaterThan(-1);
		expect(phone.slice(at, phone.indexOf('}', at))).toContain('user-select: none;');
	});

	it('still selects what a press holds to be copied', () => {
		expect(phoneRules(copyable)).toMatch(
			/:global\(button\.pressable\.copyable\) \{\s*user-select: text;/
		);
	});
});

describe('what a finger leaves behind', () => {
	const still = appCss.slice(appCss.indexOf('@media (hover: none) {\n\t:root'));
	const block = still.slice(0, still.indexOf('\n}\n'));

	it('is no hover layer and no lift, while a press and a highlighted row still answer', () => {
		expect(block).toMatch(/--layer-hover: 0%;/);
		expect(block).toMatch(/--lift-scale: 1;/);
		expect(block).toMatch(/--lift-y: 0px;/);
		expect(block).toMatch(/--lift-y-sm: 0px;/);
		expect(block).not.toMatch(/--layer-pressed:/);
		expect(block).toMatch(/--menu-row-highlight: [^;]*var\(--layer-pressed\)/);
	});

	it("is no flash of the browser's own", () => {
		expect(appCss).toMatch(/\nhtml \{\s*-webkit-tap-highlight-color: transparent;/);
	});

	it.each([
		['BackButton', backButton, '.back:hover'],
		['Tabs', tabs, '.tab:not(.here):hover'],
		['Button', button, '.danger-quiet:hover'],
		['Button', button, '.danger-ghost:hover'],
		['PickDialog', pickDialog, '.rows button:hover'],
		['MoreAbout', moreAbout, 'summary:hover'],
		['Fold', fold, 'summary:hover'],
		['SettingsShell', shell, 'nav :global(.item:hover)']
	])('is not the ground of %s, whose hover needs a pointer', (_name, source, selector) => {
		const at = source.indexOf(`${selector}`);
		expect(at).toBeGreaterThan(-1);
		expect(source.slice(0, at).trimEnd()).toMatch(/@media \(hover: hover\) \{(\s*\.fold >)?$/);
	});
});

describe("a row's press and a box, drawn a finger's size at a phone width", () => {
	it.each([
		['BackButton', backButton, '.back {', 'min-block-size: var(--touch-target);'],
		['NarrowBox', narrowBox, '.narrow {', 'block-size: var(--control-height);'],
		['PasswordInput', passwordInput, '.reveal {', 'inline-size: var(--touch-target);'],
		['Slider', slider, '.slider:not(.vertical) {', 'block-size: var(--touch-target);'],
		['PickDialog', pickDialog, '.rows button {', 'min-block-size: var(--touch-target);'],
		['RatingChoices', ratingChoices, '.choice {', 'min-block-size: var(--touch-target);'],
		['Select', select, ':global(.ui-select-item) {', 'min-block-size: var(--touch-target);'],
		['DataRow', dataRow, '.subject {', 'flex-basis: var(--row-subject-floor, 8rem);'],
		['FormCard', formCard, '.card {', '--row-pack: flex-start;'],
		['PathSteps', pathSteps, 'a {', 'padding-block: calc((var(--touch-target) - 1lh) / 2);'],
		['MoreAbout', moreAbout, 'summary {', 'padding-block: calc((var(--touch-target) - 1lh) / 2);'],
		['Fold', fold, 'summary {', 'padding-block: calc((var(--touch-target) - 1lh) / 2);'],
		[
			'HistorySentence',
			historySentence,
			'.away {',
			'padding-block: calc((var(--touch-target) - 1lh) / 2);'
		],
		[
			'RecordValue',
			recordValue,
			'.one-link {',
			'padding-block: calc((var(--touch-target) - 1lh) / 2);'
		],
		['Documentation', documentation, '.doc-menu a {', 'min-block-size: var(--touch-target);'],
		['RankedList', rankedList, 'li {', 'min-block-size: var(--ranked-row, var(--touch-target));'],
		['SectionIndex', sectionIndex, 'a {', 'min-block-size: var(--touch-target);'],
		['FiguresTable', figuresTable, "th[scope='row'] {", 'block-size: var(--touch-target);']
	])('%s', (_name, source, selector, declaration) => {
		const phone = phoneRules(source);
		const at = phone.indexOf(selector);
		expect(at).toBeGreaterThan(-1);
		expect(phone.slice(at, phone.indexOf('}', at))).toContain(declaration);
	});

	it('the Settings panel and its shell agree on what a phone is', () => {
		expect(modal).toContain(PHONE);
		expect(modal).not.toContain('@media (max-width: 700px)');
	});

	it('a tooltip never shows for a finger', () => {
		expect(tooltip).toMatch(/if \(event\.pointerType !== 'touch'\) show\(180\);/);
		expect(tooltip).toMatch(
			/function onFocus\(event: FocusEvent\) \{\s*if \(fingerLast\b[^)]*\) return;/
		);
	});
});

describe("a small press's reach at a phone width", () => {
	const OWNERS: Array<[string, string, string]> = [
		['Pressable', pressable, '.pressable::after'],
		['Button', button, '.btn.small::after'],
		['Chip', chip, 'button.body::after'],
		['SharingMark', sharingMark, 'button.mark::after'],
		['Toaster', toaster, '.close::after'],
		['Heart', heart, '.heart::after'],
		['RatingChip', ratingChip, '.mark::after'],
		['SectionHeading', sectionHeading, '.heading-link::after'],
		['Tabs', tabs, '.tab::after'],
		['Pager', pager, '.where::after'],
		['a loop mark', scrubber, '.marker::after'],
		['a link that is words', appCss, '.word-link::after']
	];

	it.each(OWNERS)('is a ring of its own on %s', (_name, source, selector) => {
		const phone = phoneRules(source);
		const at = phone.indexOf(selector);
		expect(at).toBeGreaterThan(-1);
		const rule = phone.slice(at, phone.indexOf('}', at));
		// A tab's ring is measured from its border box, its rule under the tab included, so its
		// block reach is its own pair of insets; the other rings share the one shape.
		if (selector === '.tab::after') {
			expect(rule).toContain('inset-block-start: var(--tab-short)');
			expect(rule).toContain('inset-block-end: calc(var(--tab-short) - var(--tab-rule))');
		} else {
			expect(rule).toContain(`inset-block: ${RING}`);
		}
		expect(rule).toContain(`inset-inline: ${RING}`);
	});

	it("leaves a loop mark its own size in the player's bar, where every other press is a finger's", () => {
		expect(assetView).toMatch(
			/:global\(\.player-bar button:not\(\.marker\)\) \{\s*min-inline-size: var\(--touch-target\);/
		);
		expect(assetView).not.toMatch(/\.player-bar button\)/);
		expect(scrubber).toMatch(
			/\n\t\.marker \{[^}]*inline-size: var\(--space-2\);\s*block-size: 18px;/
		);
	});

	it('keeps the pager presses a finger each, at the one press height', () => {
		/* Each press is `--control-height`, the touch target on a phone, so no ring needs room. */
		expect(pager).not.toContain('--control-height-sm');
		expect(phoneRules(pager)).not.toMatch(/\.steps \{/);
	});
});

describe('a menu, a chooser and a panel at a phone width', () => {
	it.each([
		['Select', select],
		['Popover', popover],
		['NumberInput', numberInput],
		['ContextMenuItem', contextMenuItem],
		['PickMenu', pickMenu]
	])('%s opens as the sheet from the foot', (_name, source) => {
		const branch = source.indexOf('{#if phoneWidth.yes}');
		expect(branch).toBeGreaterThan(-1);
		const sheet = source.slice(branch, source.indexOf('{:else}', branch));
		expect(sheet).toMatch(/class="(?:[^"]*\s)?menu-sheet(?:\s[^"]*)?"/);
		expect(sheet).toContain('<SheetHead ');
	});
});

describe('a settings section on a phone', () => {
	it('scrolls itself, under a strip holding the way back', () => {
		const phone = phoneRules(shell);
		expect(phone).toMatch(/\.settings \{\s*block-size: 100%;/);
		expect(phone).toMatch(/\.pane-slot > :global\(\.scroll-root\) \{\s*flex: 1 1 0;/);
		const strip = shell.indexOf('<div class="back-slot">');
		const scroller = shell.indexOf('<Scroller onviewport');
		expect(strip).toBeGreaterThan(-1);
		expect(strip).toBeLessThan(scroller);
	});
});

describe('the pager while the first page loads', () => {
	it('says nothing rather than that there is nothing', () => {
		const host = document.createElement('div');
		document.body.append(host);
		const props = {
			offset: 0,
			shown: 0,
			total: 0,
			noun: 'files',
			onfirst: vi.fn(),
			onprevious: vi.fn(),
			onnext: vi.fn(),
			onlast: vi.fn(),
			onjump: vi.fn()
		};
		drawn = mount(Pager, { target: host, props: { ...props, loading: true } });
		flushSync();
		expect(host.querySelector('.where')?.textContent?.trim()).toBe('');
		unmount(drawn);
		drawn = mount(Pager, { target: host, props });
		flushSync();
		expect(host.querySelector('.where')?.textContent?.trim()).toBe('No files');
	});
});

describe('a drawer beside the page on a phone', () => {
	it('comes from the bottom whatever edge was asked for', () => {
		phoneWidth.yes = true;
		const host = document.createElement('div');
		document.body.append(host);
		drawn = mount(DrawerProbe, {
			target: host,
			props: { open: true, beside: true, side: 'right' }
		});
		flushSync();
		expect(document.querySelector('aside.drawer')?.getAttribute('data-side')).toBe('bottom');
	});

	it('keeps its edge on a wide window', () => {
		const host = document.createElement('div');
		document.body.append(host);
		drawn = mount(DrawerProbe, {
			target: host,
			props: { open: true, beside: true, side: 'right' }
		});
		flushSync();
		expect(document.querySelector('aside.drawer')?.getAttribute('data-side')).toBe('right');
	});
});
