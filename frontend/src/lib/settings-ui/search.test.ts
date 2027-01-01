import { describe, expect, it } from 'vitest';
import type { SettingSection } from '$lib/settings-ui/settings';
import {
	DECLARED,
	everySection,
	firstMatch,
	firstResult,
	fromRegistry,
	grouped,
	indexOf,
	matchedIn,
	matching,
	nameToFind
} from './search';
import { resolveAddress, SETTINGS_SECTIONS, type SettingsSection } from './sections';
import type { Searchable } from './search';

const REGISTRY: SettingSection[] = [
	{
		name: 'Appearance',
		settings: [
			{
				key: 'appearance.theme',
				value: 'midnight',
				label: 'Theme',
				help: 'How dark the application is.'
			},
			{
				key: 'appearance.rating_scale',
				value: 5,
				label: 'Rating scale',
				help: 'How many stars a file can carry.',
				choice_labels: ['Five', 'Ten']
			}
		]
	},
	{
		name: 'Privacy',
		settings: [{ key: 'privacy.orphan', value: 1 }]
	}
];

describe('the registry half of the index', () => {
	it("files a server section by the written-down join, not by the screen's label", () => {
		const found = fromRegistry([
			{ name: 'Theater', settings: [{ key: 'theater.layout', value: 'x', label: 'Layout' }] },
			{ name: 'Identify', settings: [{ key: 'faces.enabled', value: true, label: 'Faces' }] }
		]);

		expect(found.map((one) => one.section)).toEqual(['playback', 'faces']);
	});

	it('turns a section NAME into the section id an address is built from', () => {
		const [theme] = fromRegistry(REGISTRY);

		expect(theme.section).toBe('appearance');
		expect(theme.key).toBe('appearance.theme');
	});

	it('leaves out a setting with no label rather than showing its key', () => {
		expect(fromRegistry(REGISTRY).map((one) => one.key)).not.toContain('privacy.orphan');
	});

	it('carries the words on the CHOICES as things to search by', () => {
		const scale = fromRegistry(REGISTRY).find((one) => one.name === 'Rating scale');

		expect(scale?.keywords).toBe('Five Ten');
	});
});

describe('what matches', () => {
	const index = indexOf(REGISTRY, true);

	it('finds nothing for nothing typed, rather than everything', () => {
		expect(matching(index, '')).toEqual([]);
		expect(matching(index, '   ')).toEqual([]);
	});

	it('needs every word, not any word', () => {
		expect(matching(index, 'rating scale').map((one) => one.name)).toEqual(['Rating scale']);
		expect(matching(index, 'rating theme')).toEqual([]);
	});

	it('puts a name match above a help match', () => {
		const withBoth = indexOf(
			[
				...REGISTRY,
				{ name: 'Appearance', settings: [{ key: 'a.dark', value: 1, label: 'Dark mode' }] }
			],
			true
		);

		expect(matching(withBoth, 'dark').map((one) => one.name)).toEqual(['Dark mode', 'Theme']);
	});

	it('ignores case, because nobody types a label the way it is written', () => {
		expect(matching(index, 'THEME').map((one) => one.name)).toEqual(['Theme']);
	});

	it('reaches a hand-written control through the words its pane declared', () => {
		const names = matching(index, 'invite').map((one) => one.name);

		expect(names).toContain('Guests');
	});

	it('reaches a control through a word that appears nowhere on it', () => {
		const names = matching(indexOf([], true), 'vpn').map((one) => one.name);

		expect(names).toContain('Tunnels');
	});
});

describe('where a row was found, which is what the list shows to explain itself', () => {
	const row = { name: 'Space for the log', section: 'privacy', help: 'How much Sift keeps.' };

	it('says nothing was found when nothing was typed', () => {
		expect(matchedIn(row, '')).toBeNull();
		expect(matchedIn(row, '   ')).toBeNull();
	});

	it('says nothing was found when the words are in none of the three', () => {
		expect(matchedIn(row, 'zzz')).toBeNull();
	});

	it('names the NAME when the letters are in it, however they fall', () => {
		expect(matchedIn(row, 'log')).toBe('name');
		expect(matchedIn(row, 'SPACE')).toBe('name');
	});

	it('names the KEYWORDS for a word that is in neither the name nor the sentence', () => {
		expect(matchedIn({ ...row, keywords: 'retention' }, 'retention')).toBe('keyword');
	});

	it('names the HELP for a row the sentence is the only reason for', () => {
		expect(matchedIn(row, 'much')).toBe('help');
	});

	it('needs EVERY word in one tier, so a word each side is a help match', () => {
		expect(matchedIn(row, 'log much')).toBe('help');
	});

	it('agrees with the order `matching` puts things in', () => {
		const index = indexOf(REGISTRY, true);
		for (const found of matching(index, 'dark')) {
			expect(matchedIn(found, 'dark')).not.toBeNull();
		}
	});
});

describe('the declared half', () => {
	it('names only addresses that land on a section that exists', () => {
		const ids = new Set(everySection().map((one) => one.id));

		for (const entry of DECLARED) {
			const lands = resolveAddress(entry.section, entry.key, entry.show).section;
			expect(ids, `${entry.name} names section ${entry.section}`).toContain(lands);
		}
	});

	it('gives every entry a name and something to find it by', () => {
		for (const entry of DECLARED) {
			expect(entry.name.trim()).not.toBe('');
			expect(`${entry.keywords ?? ''}${entry.help ?? ''}`.trim()).not.toBe('');
		}
	});

	it('does not declare the same thing twice', () => {
		const seen = DECLARED.map((one) => `${one.section}:${one.name}`);

		expect(new Set(seen).size).toBe(seen.length);
	});
});

describe('who an entry is offered to', () => {
	const GUEST_SECTIONS = SETTINGS_SECTIONS.filter((one) => !one.admin);
	const offered = (typed: string, admin: boolean) =>
		grouped(indexOf([], admin), admin ? SETTINGS_SECTIONS : GUEST_SECTIONS, typed).flatMap(
			(group) => group.entries.map((one) => one.name)
		);

	it("leaves an admin's entry out for a guest and keeps it for an admin", () => {
		const marked = DECLARED.filter((entry) => entry.admin);
		expect(marked.length).toBeGreaterThan(0);

		const guest = indexOf([], false);
		const admin = indexOf([], true);
		for (const entry of marked) {
			expect(guest, entry.name).not.toContain(entry);
			expect(admin, entry.name).toContain(entry);
		}
	});

	it('keeps every other entry for both', () => {
		const everybody = DECLARED.filter((entry) => !entry.admin);

		expect(indexOf([], false)).toEqual(everybody);
		expect(indexOf([], true)).toEqual(DECLARED);
	});

	it('offers a guest who types "profile folder" nothing, and an admin its block', () => {
		expect(offered('profile folder', false)).toEqual([]);
		expect(offered('profile folder', true)).toContain('File locations');
		expect(offered('clear your history', false)).toContain('Clear your history');
	});

	it('offers the two confirmations to an admin and neither to a guest, who can do neither', () => {
		for (const [typed, name] of [
			['delete from disk', 'Ask before deleting from disk'],
			['remove tag', 'Ask before removing from a file']
		]) {
			expect(offered(typed, true), typed).toContain(name);
			expect(offered(typed, false), typed).not.toContain(name);
		}
	});
});

describe('gathered under the section each thing is on', () => {
	const SECTIONS: SettingsSection[] = [
		{ id: 'appearance', label: 'Appearance', icon: 'palette' },
		{ id: 'sites', label: 'Sites', icon: 'public' },
		{ id: 'secret', label: 'Staff only', icon: 'lock' }
	];

	const INDEX: Searchable[] = [
		{ name: 'Theme', section: 'appearance', key: 'appearance.theme', help: 'How dark it is.' },
		{
			name: 'Rating scale',
			section: 'appearance',
			key: 'appearance.rating_scale',
			help: 'How many stars.'
		},
		{ name: 'Tunnels', section: 'sites', keywords: 'vpn wireguard' },
		{ name: 'Staff switch', section: 'secret', keywords: 'vpn' },
		{ name: 'Orphaned', section: 'nowhere', keywords: 'vpn' }
	];

	it('puts each thing under its own section, once', () => {
		const found = grouped(INDEX, SECTIONS, 'how');

		expect(found.map((one) => one.section.id)).toEqual(['appearance']);
		expect(found[0].entries.map((one) => one.name)).toEqual(['Theme', 'Rating scale']);
	});

	it('leads with a section whose own NAME matches, with nothing under it', () => {
		const found = grouped(INDEX, SECTIONS, 'sites');

		expect(found.map((one) => one.section.id)).toEqual(['sites']);
		expect(found[0].entries).toEqual([]);
	});

	it('keeps the order `matching` decided, so nothing is ranked twice', () => {
		const found = grouped(INDEX, SECTIONS, 'vpn');

		expect(found.map((one) => one.section.id)).toEqual(['sites', 'secret']);
	});

	it('draws nothing for a section this caller did not offer', () => {
		const forAGuest = SECTIONS.filter((one) => one.id !== 'secret');
		const found = grouped(INDEX, forAGuest, 'vpn');

		expect(found.map((one) => one.section.id)).toEqual(['sites']);
	});

	it('drops a result whose section answers to nothing at all', () => {
		const found = grouped(INDEX, SECTIONS, 'vpn').flatMap((one) => one.entries);

		expect(found.map((one) => one.name)).not.toContain('Orphaned');
	});

	it('files an entry naming a retired section under the pane that inherited it', () => {
		const withActivity: SettingsSection[] = [
			...SECTIONS,
			{ id: 'tasks', label: 'Tasks and Activity', icon: 'calendar_clock' }
		];
		const entry: Searchable = { name: 'Who did what', section: 'ledger', keywords: 'audit vpn' };
		const found = grouped([entry], withActivity, 'audit');

		expect(found.map((one) => one.section.id)).toEqual(['tasks']);
		expect(found[0].entries[0].section).toBe('ledger');
	});

	it('finds nothing for an empty box, rather than every section there is', () => {
		expect(grouped(INDEX, SECTIONS, '   ')).toEqual([]);
	});

	it('says which section the pane beside it should show', () => {
		expect(firstMatch(grouped(INDEX, SECTIONS, 'vpn'))).toBe('sites');
	});

	it('opens the first setting found on Enter, key and all, the way pressing it does', () => {
		expect(firstResult(grouped(INDEX, SECTIONS, 'rating scale'), 'rating scale')).toEqual({
			section: 'appearance',
			key: 'appearance.rating_scale',
			show: undefined
		});
	});

	it('hands a result with no key its name, to be looked for on the pane', () => {
		const heading: Searchable = { name: 'Auto-lock', section: 'privacy', keywords: 'idle' };
		const keyed: Searchable = { name: 'Rating scale', section: 'appearance', key: 'a.b' };
		expect(nameToFind(heading)).toBe('Auto-lock');
		expect(nameToFind(keyed)).toBeUndefined();
	});

	it('opens a section found by its own name on Enter as the section', () => {
		expect(firstResult(grouped(INDEX, SECTIONS, 'sites'), 'sites')).toEqual({ section: 'sites' });
		expect(firstResult(grouped(INDEX, SECTIONS, 'zzzz'), 'zzzz')).toBeNull();
	});

	it('says nothing rather than a section when nothing matched', () => {
		expect(firstMatch(grouped(INDEX, SECTIONS, 'zzzz'))).toBeNull();
	});
});

describe('the sections that moved', () => {
	const REAL_REGISTRY: SettingSection[] = [
		{
			name: 'Stash-boxes',
			settings: [{ key: 'music.lookup', value: false, label: 'Name songs with AcoustID' }]
		}
	];
	const EVERYTHING = indexOf(REAL_REGISTRY, true);
	const ALL = everySection();

	it('finds Music by its name and by AcoustID, on the Music pane', () => {
		expect(firstMatch(grouped(EVERYTHING, ALL, 'music'))).toBe('music');
		expect(firstMatch(grouped(EVERYTHING, ALL, 'acoustid'))).toBe('music');
	});

	it('finds About on the foot of Updates', () => {
		expect(firstMatch(grouped(EVERYTHING, ALL, 'about'))).toBe('updates');
	});

	it('finds the confirmations on General, and network sharing on Privacy and Security', () => {
		const lands = (typed: string) => grouped(EVERYTHING, ALL, typed).map((one) => one.section.id);
		expect(lands('ask before deleting from disk')[0]).toBe('general');
		expect(lands('share this library on your network')[0]).toBe('privacy');
		expect(lands('ask before deleting from disk')).not.toContain('editing');
		expect(lands('share this library on your network')).not.toContain('general');
		expect(lands('firewall')).toContain('privacy');
		expect(lands('firewall')).not.toContain('general');
	});
});

describe('one place, one result', () => {
	it("shows the default tunnel for a swap once, on the row Swaps' Tunnels group draws", () => {
		const registry: SettingSection[] = [
			{
				name: 'Privacy',
				settings: [
					{
						key: 'swap.default_tunnel',
						value: '',
						label: 'Default tunnel',
						help: 'The tunnel a swap goes through.'
					}
				]
			}
		];
		const found = grouped(indexOf(registry, true), everySection(), 'default tunnel');
		const rows = found.flatMap((one) => one.entries).filter((one) => one.name === 'Default tunnel');
		expect(rows).toHaveLength(1);
		const only = rows[0];
		expect(resolveAddress(only.section, only.key, only.show)).toMatchObject({
			section: 'swaps',
			key: 'swaps.default_tunnel'
		});
	});
});

describe('a name that begins with what was typed', () => {
	it('comes before a name that has it further in', () => {
		const index: Searchable[] = [
			{ name: 'Ask about a match above', section: 'faces', key: 'faces.ask' },
			{ name: 'Version', section: 'updates', key: 'updates.version' }
		];
		expect(matching(index, 'ver').map((one) => one.name)).toEqual(['Version']);
		expect(matching(index, 'about').map((one) => one.name)).toEqual(['Ask about a match above']);
	});

	it('lands a search for "version" on Updates, over a setting that says it further in', () => {
		const registry: SettingSection[] = [
			{
				name: 'Identify',
				settings: [{ key: 'faces.ask', value: true, label: 'Ask about a newer version' }]
			}
		];
		expect(firstMatch(grouped(indexOf(registry, true), everySection(), 'version'))).toBe('updates');
	});
});
