import { beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Fields, fields as shared } from '$lib/entity/records.svelte';
import { saveSettings } from '$lib/settings-ui/settings';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

const settings = vi.hoisted(() => ({ values: vi.fn() }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: settings.values
}));

const mocked = vi.mocked(api);

const ANSWER = {
	subjects: {
		person: [
			{
				key: 'aliases',
				subject: 'person',
				label: 'Aliases',
				kind: 'names',
				shown: 'record',
				editable: true,
				help: null
			},
			{
				key: 'details',
				subject: 'person',
				label: 'Details',
				kind: 'paragraph',
				shown: 'more',
				editable: true,
				help: null
			},
			{
				key: 'eye_color',
				subject: 'person',
				label: 'Eye color',
				kind: 'word',
				shown: 'every',
				editable: true,
				help: null
			}
		]
	}
};

let fields: Fields;

beforeEach(() => {
	vi.clearAllMocks();
	settings.values.mockResolvedValue(new Map());
	fields = new Fields();
});

it('asks for itself the first time anything reads it, with no screen having to remember', async () => {
	mocked.get.mockResolvedValue(ANSWER);

	const first = fields.of('person');

	expect(first).toEqual([]);
	expect(mocked.get).toHaveBeenCalledWith('/records/fields');
});

it('asks once however many surfaces read it', async () => {
	mocked.get.mockResolvedValue(ANSWER);

	fields.of('person');
	fields.onRecord('person');
	fields.behindMore('person');
	await fields.load();
	fields.of('person');

	expect(mocked.get).toHaveBeenCalledTimes(1);
});

it('splits a subject into what is drawn without asking and what is behind the switch', async () => {
	mocked.get.mockResolvedValue(ANSWER);
	await fields.load();

	expect(fields.onRecord('person').map((one) => one.key)).toEqual(['aliases']);
	expect(fields.behindMore('person').map((one) => one.key)).toEqual(['details']);
	expect(fields.of('person').map((one) => one.key)).toEqual(['aliases', 'details', 'eye_color']);
});

it('leaves out the fields only a stash-box fills in until they have been asked for', async () => {
	mocked.get.mockResolvedValue(ANSWER);
	await fields.load();

	expect(fields.showEvery).toBe(false);
	expect(fields.behindMore('person').map((one) => one.key)).toEqual(['details']);
	expect(fields.drawn('person').map((one) => one.key)).toEqual(['aliases', 'details']);
});

it("draws them once the switch is on, in the record's own order rather than in a group", async () => {
	mocked.get.mockResolvedValue(ANSWER);
	settings.values.mockResolvedValue(new Map([['records.show_every_field', true]]));
	await fields.load();

	expect(fields.showEvery).toBe(true);
	expect(fields.behindMore('person').map((one) => one.key)).toEqual(['details', 'eye_color']);
	expect(fields.drawn('person').map((one) => one.key)).toEqual(['aliases', 'details', 'eye_color']);
});

it('follows the switch as it is saved, and nothing else that is', async () => {
	await saveSettings({ 'records.show_every_field': true });
	expect(shared.showEvery).toBe(true);

	await saveSettings({ 'another.setting': false });
	expect(shared.showEvery).toBe(true);

	await saveSettings({ 'records.show_every_field': false });
	expect(shared.showEvery).toBe(false);
});

it('keeps the registry when the preference cannot be read', async () => {
	mocked.get.mockResolvedValue(ANSWER);
	settings.values.mockRejectedValue(new Error('no'));
	await fields.load();

	expect(fields.showEvery).toBe(false);
	expect(fields.of('person')).toHaveLength(3);
});

it('a server that refuses leaves an empty registry and does not ask again every frame', async () => {
	mocked.get.mockRejectedValue(new Error('no'));

	await fields.load();
	fields.of('person');
	fields.of('site');

	expect(fields.of('person')).toEqual([]);
	expect(mocked.get).toHaveBeenCalledTimes(1);
});

it('asks again when somebody else signs in, as a guest is not told of every field', async () => {
	const { session } = await import('$lib/shell/session.svelte');
	mocked.get.mockResolvedValue(ANSWER);
	session.viewer = { id: 'guest-1', role: 'guest' } as NonNullable<typeof session.viewer>;
	await fields.load();
	fields.of('person');
	await Promise.resolve();
	expect(mocked.get).toHaveBeenCalledTimes(1);

	session.viewer = { id: 'admin-1', role: 'admin' } as NonNullable<typeof session.viewer>;
	fields.of('person');
	await Promise.resolve();

	expect(mocked.get).toHaveBeenCalledTimes(2);
	session.viewer = undefined;
});
