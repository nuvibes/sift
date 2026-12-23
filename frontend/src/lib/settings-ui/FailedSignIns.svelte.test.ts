/* Failed sign-ins: how many, how many from outside, and a caution only where the password was right. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn() }
}));

import FailedSignIns from './FailedSignIns.svelte';
import { api } from '$lib/api/client';
import { FIRST_FEW } from '$lib/components/common/first-few';
import { onRecord, span } from '$lib/shell/when';
import { FAILED } from './Privacy.search';

const HOUR = 3600;
/* Two days back, so no line's day turns over while a test runs. */
const AN_HOUR = (Math.floor(Date.now() / 1000 / HOUR) - 48) * HOUR;

/** That many hours, newest first, the first with one try, the second with two, and on. */
const hours = (many: number) =>
	Array.from({ length: many }, (_, back) => ({ at: AN_HOUR - back * HOUR, tries: back + 1 }));

const told = (outside_hours: { at: number; tries: number }[], password_right = 0) => {
	const outside = outside_hours.reduce((sum, one) => sum + one.tries, 0);
	return Promise.resolve({
		tries: outside + 2,
		outside,
		password_right,
		last_at: AN_HOUR + 60,
		outside_hours
	});
};

const lines = () => [...host.querySelectorAll('li')].map((line) => line.textContent?.trim());

function press(words: string) {
	const found = [...host.querySelectorAll<HTMLElement>('summary, button')].find(
		(one) => one.textContent?.trim() === words
	);
	if (!found) throw new Error(`no "${words}"`);
	found.click();
	flushSync();
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.clearAllMocks();
});

async function draw(answer: Promise<unknown>, until: string) {
	vi.mocked(api.get).mockReturnValue(answer as never);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FailedSignIns, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain(until);
	});
}

describe('failed sign-ins', () => {
	it('says none, with no caution', async () => {
		await draw(
			Promise.resolve({
				tries: 0,
				outside: 0,
				password_right: 0,
				last_at: null,
				outside_hours: []
			}),
			'None'
		);
		expect(host.textContent).toContain(FAILED.help);
		expect(host.querySelector('.caution')).toBeNull();
	});

	it('counts those from outside, and cautions where the password was right', async () => {
		const last_at = Math.floor(Date.now() / 1000) - 3 * 3600;
		await draw(
			Promise.resolve({
				tries: 12,
				outside: 9,
				password_right: 1,
				last_at,
				outside_hours: hours(3)
			}),
			'12'
		);
		// The control column holds the bare count; where they came from is said under the row.
		expect(host.querySelector('.fact')?.textContent?.trim()).toBe('12');
		expect(host.textContent).toContain('9 came from outside your network.');
		expect(host.textContent).not.toContain('12, 9 from outside');
		expect(host.textContent).toContain('3 hours ago');
		expect(host.querySelector('.caution')?.textContent).toContain(FAILED.passwordKnown(1));
	});

	it('names the one hour every sign-in from outside came in, with nothing to open', async () => {
		await draw(told([{ at: AN_HOUR, tries: 3 }]), '5');
		const when = onRecord(AN_HOUR, { inline: true });
		expect(host.textContent).toContain(
			`3 came from outside your network in the hour starting ${when}.`
		);
		expect(host.querySelector('details')).toBeNull();
	});

	it('opens the count from outside to its hours, a first few and then more', async () => {
		await draw(told(hours(FIRST_FEW + 2)), 'came from outside your network.');
		expect(host.querySelector('details')?.open).toBe(false);
		press('Show which');
		expect(host.querySelector('details')?.open).toBe(true);
		expect(lines()).toHaveLength(FIRST_FEW);
		expect(lines().slice(0, 2)).toEqual([
			`${span(AN_HOUR, AN_HOUR + HOUR)}: 1 failed sign-in`,
			`${span(AN_HOUR - HOUR, AN_HOUR)}: 2 failed sign-ins`
		]);
		press('Show 2 more');
		expect(lines()).toHaveLength(FIRST_FEW + 2);
	});

	it('offers no hours where every sign-in was refused at home', async () => {
		await draw(told([], 1), FAILED.passwordKnown(1));
		expect(host.querySelector('details')).toBeNull();
		expect(host.textContent).not.toContain('outside your network');
	});

	it('says when they could not be read', async () => {
		await draw(Promise.reject(new Error('gone')), FAILED.unread);
	});
});
