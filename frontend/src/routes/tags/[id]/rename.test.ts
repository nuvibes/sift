/* Rename from a tag's own page: Options, Rename, the box holding the name as it is, Save writes the
 * new name to that tag by id. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const put = vi.hoisted(() => vi.fn());

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = vi.fn((path: string) => {
		if (path === '/tags/t1') {
			return Promise.resolve({ id: 't1', name: 'Harbor', asset_count: 3, size_bytes: 30 });
		}
		return new Promise(() => {});
	});
	const unanswered = vi.fn(() => new Promise(() => {}));
	put.mockImplementation((_path: string, options: { body: { name: string } }) =>
		Promise.resolve({ id: 't1', name: options.body.name, asset_count: 0, size_bytes: 30 })
	);
	return { ...real, api: { get, post: unanswered, put, del: unanswered } };
});

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { state: {}, params: { id: 't1' }, url: new URL('http://localhost/tags/t1') }
}));

const { session } = await import('$lib/shell/session.svelte');
const { toasts } = await import('$lib/shell/toasts.svelte');
const { ApiError } = await import('$lib/api/client');
const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	session.viewer = undefined;
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 20; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
}

function button(named: string): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button, [role="menuitem"]')].find(
		(one) =>
			one.getAttribute('aria-label') === named ||
			// Letters only: a menu's words sit beside an icon's own characters.
			one.textContent?.replace(/[^A-Za-z ]/g, '').trim() === named
	);
	if (!found) throw new Error(`no button "${named}"`);
	return found;
}

it('renames the tag by its id from the Options menu', async () => {
	session.viewer = { role: 'admin' } as NonNullable<typeof session.viewer>;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	await settle();

	button('Options').click();
	await settle();
	button('Rename').click();
	await settle();

	const box = document.querySelector<HTMLInputElement>('input[maxlength="64"]');
	expect(box?.value).toBe('Harbor');
	box!.value = 'Harbour';
	box!.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
	button('Save').click();
	await settle();

	expect(put).toHaveBeenCalledWith('/tags/t1', { body: { name: 'Harbour' } });
});

it('offers Edit sharing on the tag itself, as its wall does', async () => {
	session.viewer = { role: 'admin' } as NonNullable<typeof session.viewer>;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	await settle();

	button('Options').click();
	await settle();
	button('Edit sharing').click();
	await settle();

	// The panel names what it is open on.
	expect(document.body.textContent).toContain('Harbor');
	expect(document.querySelector('[role="dialog"], [role="alertdialog"]')).not.toBeNull();
});

it("says a name in use in the wall's words", async () => {
	const shown = vi.spyOn(toasts, 'show');
	put.mockRejectedValueOnce(new ApiError(409, 'Conflict'));
	session.viewer = { role: 'admin' } as NonNullable<typeof session.viewer>;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	await settle();

	button('Options').click();
	await settle();
	button('Rename').click();
	await settle();
	const box = document.querySelector<HTMLInputElement>('input[maxlength="64"]');
	box!.value = 'Lakeside';
	box!.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
	button('Save').click();
	await settle();

	expect(shown).toHaveBeenCalledWith('You already have a tag called "Lakeside"', {
		tone: 'error',
		failure: expect.anything()
	});
});
