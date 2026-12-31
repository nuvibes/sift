/* Settings as somebody opens it: the panel over the app, its way out, and each section's pane
 * drawn whole inside it with the section's own title. The server is out of reach, so every pane
 * shows what it shows before (or without) an answer. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/library'), state: {}, params: {} }
}));

const { api } = await import('$lib/api/client');
const { session } = await import('$lib/shell/session.svelte');
const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const SettingsModal = (await import('./SettingsModal.svelte')).default;

let host: HTMLElement | undefined;
let drawn: Record<string, unknown> | undefined;
/** What the server answers, by path; anything else is out of reach. */
let answers: Record<string, unknown> = {};

beforeEach(() => {
	answers = {};
	session.viewer = { role: 'admin', username: 'ava' } as typeof session.viewer;
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path in answers) return structuredClone(answers[path]) as never;
		throw new Error('offline');
	});
	vi.spyOn(api, 'post').mockRejectedValue(new Error('offline'));
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	host?.remove();
	session.viewer = undefined;
	vi.restoreAllMocks();
});

async function open(section: string, onclose = () => {}): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(SettingsModal, { target: host, props: { section, onclose } });
	flushSync();
	await tick();
	flushSync();
	return host;
}

function title(where: HTMLElement): string {
	/* The heading's text after its icon. */
	const heading = where.querySelector('.section-body h1, .section-body h2')?.textContent ?? '';
	return heading.replace(/^[^A-Za-z]+/, '').trim();
}

describe('the panel', () => {
	it('is a dialog named Settings, and its close button closes it', async () => {
		const closed = vi.fn();
		const where = await open('appearance', closed);
		expect(where.querySelector('[role="dialog"]')?.getAttribute('aria-label')).toBe('Settings');
		where.querySelector<HTMLButtonElement>('.close-slot button')?.click();
		expect(closed).toHaveBeenCalledTimes(1);
	});

	it('has one way out on a phone: the arrow, and no close beside it', async () => {
		phoneWidth.yes = true;
		const where = await open('appearance');
		expect(where.querySelector('.close-slot')).toBeNull();
		expect(where.querySelector('.back-slot a')?.getAttribute('href')).toBe('/more');
	});

	it('is the screen over the bottom bar on a phone, not a dialog over the app', async () => {
		phoneWidth.yes = true;
		const where = await open('get-to-know');
		const panel = where.querySelector<HTMLElement>('[role="dialog"]') as HTMLElement;
		// No veil to lie over the bar, and the bar is not shut out of what a reader can reach.
		expect(where.querySelector('.veil')).toBeNull();
		expect(panel.hasAttribute('aria-modal')).toBe(false);

		// Tab goes on from the last control, to the bar.
		const focusable = panel.querySelectorAll<HTMLElement>('a[href], button:not([disabled])');
		focusable[focusable.length - 1].focus();
		const forward = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
		window.dispatchEvent(forward);
		expect(forward.defaultPrevented).toBe(false);
	});

	it('is a dialog with a veil beside it in a wide window', async () => {
		const where = await open('get-to-know');
		expect(where.querySelector('.veil')).not.toBeNull();
		expect(where.querySelector('[role="dialog"]')?.getAttribute('aria-modal')).toBe('true');
	});

	it('is one sheet for a table, a page of rows and a short page', async () => {
		const dressed = async (section: string) => {
			const panel = (await open(section)).querySelector('.panel')!;
			const how = [panel.className, panel.getAttribute('style')];
			await unmount(drawn!);
			drawn = undefined;
			return how;
		};
		const table = await dressed('tasks');
		expect(await dressed('appearance')).toEqual(table);
		expect(await dressed('insights')).toEqual(table);
	});

	it('closes on Escape', async () => {
		const closed = vi.fn();
		await open('appearance', closed);
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		expect(closed).toHaveBeenCalledTimes(1);
	});

	it('keeps Tab inside the panel, round from the last control to the first and back', async () => {
		const where = await open('get-to-know');
		const panel = where.querySelector<HTMLElement>('[role="dialog"]') as HTMLElement;
		const focusable = panel.querySelectorAll<HTMLElement>('a[href], button:not([disabled])');
		const first = focusable[0];
		const last = focusable[focusable.length - 1];

		last.focus();
		const forward = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
		window.dispatchEvent(forward);
		expect(forward.defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);

		const back = new KeyboardEvent('keydown', {
			key: 'Tab',
			shiftKey: true,
			bubbles: true,
			cancelable: true
		});
		window.dispatchEvent(back);
		expect(back.defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
	});

	it('opens an unknown section on the first one this account may open', async () => {
		const where = await open('nowhere');
		expect(title(where)).toBe('Folders');
	});
});

describe('Folders', () => {
	function root(id: string, name: string) {
		return {
			id,
			name,
			path: `D:/${name}`,
			kind: 'local',
			machine: null,
			created_at: 1_700_000_000,
			presence: 'here',
			reachable: true,
			restricted: false,
			restricted_here: false,
			shared: false,
			shared_here: false,
			vault: false
		};
	}

	it('lists every library folder, each with its own menu, and opens one to show inside', async () => {
		answers['/library/folders'] = { folders: [] };
		answers['/library/roots'] = { roots: [root('r1', 'Holiday drive'), root('r2', 'Phone')] };
		const where = await open('library');
		await vi.waitFor(() => expect(where.textContent).toContain('Holiday drive'));
		expect(where.textContent).toContain('Phone');
		expect(where.querySelector('[aria-label="More for Phone"]')).not.toBeNull();

		where
			.querySelector<HTMLElement>('[aria-label="Show more: what is inside Holiday drive"]')
			?.click();
		await tick();
		flushSync();
		expect(where.textContent).toContain("This folder doesn't have any subfolders.");
	});

	it("says why the folders couldn't be read", async () => {
		const where = await open('library');
		await vi.waitFor(() => expect(where.querySelector('[role="alert"], .problem')).not.toBeNull());
	});
});

describe('each section, drawn whole', () => {
	it.each([
		['library', 'Folders'],
		['sites', 'Sites and Tunnels'],
		['downloads', 'Downloads'],
		['stash-boxes', 'Stash-boxes'],
		['privacy', 'Privacy and Security'],
		['get-to-know', 'Get to know Sift'],
		['appearance', 'Appearance']
	])('%s under its own title', async (section, label) => {
		const where = await open(section);
		expect(title(where)).toBe(label);
		expect(where.querySelector('.section-body')?.getAttribute('data-section')).toBe(section);
	});
});
