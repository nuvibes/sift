/* What more there is to read about a setting: a fold under it, and on a phone a press at its row's
 * end that opens a sheet of the same words. */
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, expect, it } from 'vitest';

import MoreAbout from './MoreAbout.svelte';
import { phoneWidth } from './phone-width.svelte';

let drawn: ReturnType<typeof mount> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

function draw(props: { about?: string; row?: () => string }): void {
	drawn = mount(MoreAbout, {
		target: document.body,
		props: { text: 'Kept for a week.', ...props }
	});
	flushSync();
}

async function opened(): Promise<HTMLElement> {
	document.querySelector('button')!.click();
	flushSync();
	await tick();
	return document.querySelector<HTMLElement>('[role="dialog"]')!;
}

it('is a fold under the setting on a desktop window', () => {
	draw({ row: () => 'Old copies' });
	expect(document.querySelector('summary')?.textContent).toBe('More about this');
	expect(document.querySelector('button')).toBeNull();
});

it("is a press by the same name at the row's end on a phone, opening the same words", async () => {
	phoneWidth.yes = true;
	draw({ row: () => 'Old copies' });
	expect(document.querySelector('details')).toBeNull();
	expect(document.querySelector('button')?.getAttribute('aria-label')).toBe('More about this');
	const sheet = await opened();
	expect(sheet.querySelector('.title')?.textContent).toBe('Old copies');
	expect(sheet.querySelector('.said')?.textContent).toBe('Kept for a week.');
});

it('names the sheet by its own words where the row has no name', async () => {
	phoneWidth.yes = true;
	draw({ about: 'copies', row: () => '' });
	expect((await opened()).querySelector('.title')?.textContent).toBe('More about copies');
});

it('stays a fold on a phone where it ends no row', () => {
	phoneWidth.yes = true;
	draw({});
	expect(document.querySelector('details.more')).not.toBeNull();
});
