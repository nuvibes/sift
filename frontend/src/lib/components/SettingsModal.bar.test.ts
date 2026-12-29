/*
 * A phone keeps its bottom bar while Settings is open.
 *
 * The Settings page is a fixed box over the app, so nothing but its own foot keeps it off the bar:
 * it ends where the bar begins, and only while the bar is drawn (the layout takes the bar away
 * while the keyboard is up, and the page then has the whole screen).
 */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PHONE_WIDTH } from '$lib/components/common/phone-width.svelte';

const sheet = readFileSync('src/lib/components/SettingsModal.svelte', 'utf8');
const tabs = readFileSync('src/lib/components/shell/MobileTabs.svelte', 'utf8');
const phone = sheet.slice(sheet.indexOf(`@media ${PHONE_WIDTH} {`));

describe("the Settings page's foot on a phone", () => {
	it('has a phone rule at all', () => {
		expect(sheet).toContain(`@media ${PHONE_WIDTH} {`);
	});

	it('stands on the bar: its tabs, its rule and the room under them', () => {
		expect(phone).toMatch(
			/:global\(body:has\(nav\[data-phone-tabs\]\)\) \.panel \{\s*inset-block-end: calc\(var\(--tab-bar-height\) \+ var\(--safe-bottom\) \+ 1px\);/
		);
	});

	it('is told the bar is there by the bar itself', () => {
		expect(tabs).toMatch(/<nav class="tabs" aria-label="Main" data-phone-tabs>/);
		// The rule it adds to: the bar's own line over its tabs.
		expect(tabs).toMatch(/border-top: 1px solid/);
		expect(tabs).toMatch(/min-height: var\(--tab-bar-height\)/);
		expect(tabs).toMatch(/padding-bottom: var\(--safe-bottom\)/);
	});
});

describe('the veil a wide window keeps', () => {
	const veil = readFileSync('src/lib/components/common/Veil.svelte', 'utf8');

	it('is drawn in a block of its own, for a wide window only', () => {
		expect(sheet).toMatch(/\{#if !phoneWidth\.yes\}<Veil [^>]*\/>\{\/if\}/);
	});

	it('still fades in and out with the panel from inside that block', () => {
		// A fade that waits for its nearest block never plays here: that block is the window's
		// width, which does not change as Settings opens. The browser test `motion.spec.ts` sees it.
		expect(veil).toMatch(/\ttransition:veil\|global\n/);
	});
});
