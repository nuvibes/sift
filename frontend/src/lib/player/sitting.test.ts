import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const post = vi.fn(async (_path: string, _options?: unknown) => ({}) as unknown);
vi.mock('$lib/api/client', () => ({
	api: {
		post: (path: string, options?: unknown) => post(path, options),
		get: vi.fn(async () => ({})),
		put: vi.fn(async () => ({}))
	}
}));

const { handOffSitting, inTheCorner, newSitting, newSittingId, noteMagnified } =
	await import('./sitting.svelte');

const PANEL = { screen: 'panel', opened_from: 'library' } as const;

let clock = 0;

beforeEach(() => {
	vi.clearAllMocks();
	clock = 1_000;
	vi.spyOn(performance, 'now').mockImplementation(() => clock);
});

afterEach(() => vi.restoreAllMocks());

async function settle() {
	for (let turn = 0; turn < 4; turn++) await Promise.resolve();
}

function reports() {
	return post.mock.calls.map(
		(call) => [String(call[0]), (call[1] as { body: Record<string, unknown> }).body] as const
	);
}

it('earns the view on the way in, with no time on it', async () => {
	const sitting = newSitting();

	sitting.start('asset-1', PANEL);
	await settle();

	const [path, body] = reports()[0];
	expect(path).toBe('/assets/asset-1/view');
	expect(body.watch_ms).toBe(0);
	expect(body.already_reported_ms).toBeNull();
});

it('reports the time on the way out, saying a piece has already gone', async () => {
	const sitting = newSitting();

	sitting.start('asset-1', PANEL);
	await settle();
	clock += 4_000;
	sitting.end();
	await settle();

	const [, body] = reports()[1];
	expect(body.watch_ms).toBe(4_000);
	expect(body.already_reported_ms).toBe(0);
	expect(body.ended).toBe(false);
	expect(body.position_ms).toBe(0);
});

it('says nothing at all when there was no sitting to end', () => {
	const sitting = newSitting();

	sitting.end();

	expect(reports()).toHaveLength(0);
});

it('finishes the previous picture off before starting the next', async () => {
	const sitting = newSitting();

	sitting.start('asset-1', PANEL);
	await settle();
	clock += 2_000;
	sitting.start('asset-2', PANEL);
	await settle();

	const sent = reports();
	expect(sent.map(([path]) => path)).toEqual([
		'/assets/asset-1/view',
		'/assets/asset-1/view',
		'/assets/asset-2/view'
	]);
	expect(sent[1][1].watch_ms).toBe(2_000);
	expect(sitting.on).toBe('asset-2');
});

it('carries the whole sitting when the opening report never landed', async () => {
	const sitting = newSitting();

	post.mockRejectedValueOnce(new Error('the network went'));
	sitting.start('asset-1', PANEL);
	await settle();
	clock += 3_000;
	sitting.end();
	await settle();

	const [, body] = reports()[1];
	expect(body.watch_ms).toBe(3_000);
	expect(body.already_reported_ms).toBeNull();
});

it('does not correct a file that has already been left', async () => {
	const sitting = newSitting();

	post.mockRejectedValueOnce(new Error('the network went'));
	sitting.start('asset-1', PANEL);
	sitting.start('asset-2', PANEL);
	await settle();
	clock += 1_000;
	sitting.end();
	await settle();

	const closing = reports()[reports().length - 1];
	expect(closing[0]).toBe('/assets/asset-2/view');
	expect(
		closing[1].already_reported_ms,
		"the first file's failure cleared the second file's opening piece"
	).toBe(0);
});

it('gives every screen its own record', async () => {
	const corner = newSitting();
	const full = newSitting();

	corner.start('asset-1', PANEL);
	full.start('asset-2', PANEL);
	await settle();

	expect(corner.on).toBe('asset-1');
	expect(full.on).toBe('asset-2');
	expect(reports().map(([path]) => path)).toEqual(['/assets/asset-1/view', '/assets/asset-2/view']);
});

it('names the sitting, and both pieces carry the same name', async () => {
	const sitting = newSitting();

	sitting.start('asset-1', PANEL);
	await settle();
	clock += 4_000;
	sitting.end();
	await settle();

	const [opening, leaving] = reports().map(([, body]) => body);
	expect(opening.sitting).toEqual(expect.any(String));
	expect(String(opening.sitting).length).toBeGreaterThan(16);
	expect(leaving.sitting).toBe(opening.sitting);
});

it('gives the next file a name of its own', async () => {
	const sitting = newSitting();

	sitting.start('asset-1', PANEL);
	await settle();
	sitting.start('asset-2', PANEL);
	await settle();

	const names = reports().map(([, body]) => body.sitting);
	expect(new Set(names).size).toBe(2);
});

it('mints its name without the API that plain http does not have', async () => {
	const withoutIt = { getRandomValues: crypto.getRandomValues.bind(crypto) } as Crypto;
	vi.spyOn(globalThis, 'crypto', 'get').mockReturnValue(withoutIt);

	expect(newSittingId()).toMatch(/^[0-9a-f]{32}$/);
});

it('says where it happened on both pieces, so the server keeps it whichever lands', async () => {
	const sitting = newSitting();
	const place = {
		screen: 'panel',
		opened_from: 'loops',
		loop: 'a-saved-loop',
		kept_filter: null
	} as const;

	sitting.start('asset-1', place);
	await settle();
	clock += 2_000;
	sitting.end();
	await settle();

	for (const [, body] of reports()) {
		expect(body).toMatchObject(place);
	}
	expect(reports()).toHaveLength(2);
});

it('hands a picture to the corner as ONE sitting, reported once on the way out', async () => {
	const panel = newSitting();
	const corner = newSitting();

	panel.start('handed-1', PANEL);
	await settle();
	clock += 3_000;
	const baton = handOffSitting('handed-1', 'panel');
	expect(baton).not.toBeNull();
	corner.resume(baton!);
	panel.end();
	await settle();
	expect(reports()).toHaveLength(1);

	clock += 5_000;
	corner.end();
	await settle();

	const [opening, leaving] = reports().map(([, body]) => body);
	expect(reports()).toHaveLength(2);
	expect(leaving.sitting).toBe(opening.sitting);
	expect(leaving.watch_ms).toBe(8_000);
	expect(leaving.already_reported_ms).toBe(0);
	expect(leaving).toMatchObject(PANEL);
});

it('hands over nothing for a file the screen is not sitting with', () => {
	const panel = newSitting();
	panel.start('handed-1', PANEL);

	expect(handOffSitting('handed-2', 'panel')).toBeNull();
	expect(handOffSitting('handed-1', 'corner')).toBeNull();
	expect(panel.on).toBe('handed-1');
	panel.end();
});

it('says on the way out whether the picture was magnified, and false is said too', async () => {
	const looked = newSitting();
	const magnified = newSitting();
	looked.start('asset-1', PANEL);
	magnified.start('asset-2', PANEL);

	noteMagnified('asset-2');
	looked.end();
	magnified.end();
	await settle();

	const closing = reports().filter(
		([, body]) => body.watch_ms !== 0 || body.already_reported_ms === 0
	);
	expect(closing.map(([path, body]) => [path, body.magnified])).toEqual([
		['/assets/asset-1/view', false],
		['/assets/asset-2/view', true]
	]);
	expect(closing.every(([, body]) => body.fullscreen_ms === 0)).toBe(true);
});

it('carries the magnifying across a hand-over to the corner', async () => {
	const panel = newSitting();
	const corner = newSitting();
	panel.start('asset-1', PANEL);
	noteMagnified('asset-1');

	const baton = handOffSitting('asset-1', 'panel');
	expect(baton?.magnified).toBe(true);
	corner.resume(baton!);
	corner.end();
	await settle();

	expect(reports().at(-1)?.[1].magnified).toBe(true);
});

it('says a file carried on in the corner was opened from what the panel was opened from', () => {
	const from = {
		screen: 'panel',
		opened_from: 'person',
		opened_from_id: '01HX0000000000000000000901',
		loop: null,
		kept_filter: null
	} as const;

	expect(inTheCorner(from)).toMatchObject({
		screen: 'corner',
		opened_from: 'person',
		opened_from_id: '01HX0000000000000000000901'
	});
	expect(inTheCorner(null)).toEqual({ screen: 'corner' });
});
