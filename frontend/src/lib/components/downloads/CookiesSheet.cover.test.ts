/* The cookies sheet before there is any list of Sites, replacing what is saved, a file chosen
 * rather than dropped, and the steps for getting one. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import CookiesSheet from './CookiesSheet.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, del: vi.fn() }
}));

const site = (key: string, name: string) => ({
	key,
	name,
	hosts: [`${key}.example`],
	media: [],
	walls: [],
	bulk: false,
	tested: true,
	supported: true,
	names_creators: false,
	cookies: 'required',
	cookies_why: 'Every post needs cookies.',
	cookies_with_a_tool: null
});
const SAVED = {
	id: 'c-1',
	site: 'quillhouse',
	state: 'saved',
	expires_at: null,
	expires_last: null,
	last_used_at: null,
	status: null,
	updated_at: null
};

let drawn: Record<string, unknown> | null = null;
let sites: ReturnType<typeof site>[];

beforeEach(() => {
	sites = [site('quillhouse', 'Quillhouse'), site('tidewater', 'Tidewater')];
	mocks.get.mockImplementation(async (path: string) =>
		path === '/supported-sites' ? sites : sites.length > 0 ? [SAVED] : []
	);
	mocks.post.mockResolvedValue({ cookies: 3, domains: [], expires_at: null, expired: false });
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw(at: string | null = null) {
	const props = reactiveProps({ open: true, site: at });
	drawn = mount(CookiesSheet, { target: document.body, props }) as Record<string, unknown>;
	await settle();
	return props;
}

const text = () => words(document.body);

async function press(label: string) {
	const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	);
	if (!button) throw new Error(`no button reading ${label}`);
	button.click();
	await settle();
}

it('says there is no Site to add cookies for where Sift knows none', async () => {
	sites = [];
	await draw();

	expect(text()).toContain('No Sites to show');
	expect(text()).toContain("so there's nothing to add cookies for");
	expect(document.querySelector('input')).toBeNull();
	expect(document.querySelector('.sites')).toBeNull();
});

describe('replacing the cookies of a Site', () => {
	it('opens the form on that Site, empty, with nothing to save yet', async () => {
		await draw();

		await press('Replace the Quillhouse cookies');

		expect(text()).toContain('Add cookies for Quillhouse');
		expect(document.querySelector('textarea')?.value).toBe('');
		expect(mocks.post).not.toHaveBeenCalled();
		const save = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
			(one) => words(one) === 'Save cookies'
		);
		expect(save?.disabled).toBe(true);
	});
});

describe('a file that was chosen', () => {
	async function choose(file: File) {
		const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
		Object.defineProperty(input, 'files', { configurable: true, value: [file] });
		input.dispatchEvent(new Event('change', { bubbles: true }));
		await vi.waitFor(async () => {
			await settle();
			expect(document.querySelector('.readback')).toBeTruthy();
		});
	}

	it('is put in the box and read back for the Site it was chosen for, and not saved', async () => {
		await draw('tidewater');

		await choose(new File(['a line of cookies\n'], 'cookies.txt'));

		expect(document.querySelector('textarea')?.value).toBe('a line of cookies\n');
		expect(mocks.post.mock.calls).toEqual([
			['/site-connections/preview', { body: { site: 'tidewater', cookie: 'a line of cookies' } }]
		]);
		expect(words(document.querySelector('.readback'))).toContain(
			'Read: 3 cookies, with no expiry date'
		);
	});
});

it('shows how to get a cookies file from the Site the form is for', async () => {
	await draw('tidewater');
	expect(document.querySelector('.steps')).toBeNull();

	await press('Show how to get a cookies file');

	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelectorAll('.steps > li')).toHaveLength(3);
	});
	const steps = [...document.querySelectorAll('.steps > li')].map(words);
	expect(steps[0]).toContain("Tidewater in your browser and check that you're signed in.");
	expect(steps[1]).toContain('export the cookies for Tidewater.');
	expect(steps[2]).toContain('Drop the file the extension saves here');
});
