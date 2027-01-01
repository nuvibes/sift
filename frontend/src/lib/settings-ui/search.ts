// SPDX-License-Identifier: AGPL-3.0-or-later

import type { SettingEntry, SettingSection } from '$lib/settings-ui/settings';
import { REGISTRY_HOME, SETTINGS_GROUPS, resolveAddress, type SettingsSection } from './sections';
import { crumbsOf } from './settings-path';

import { SEARCHABLE as music } from './Music.search';
import { SEARCHABLE as getToKnow } from './GetToKnow.search';
import { SEARCHABLE as insights } from './Insights.search';
import { SEARCHABLE as recognitionSwitches } from './RecognitionSection.search';
import { SEARCHABLE as users } from './Users.search';
import { SEARCHABLE as backup } from './Backup.search';
import { SEARCHABLE as editing } from './Editing.search';
import { SEARCHABLE as faces } from './Faces.search';
import { SEARCHABLE as watermarks } from './Watermarks.search';
import { SEARCHABLE as graphicsCard } from './GraphicsCard.search';
import { SEARCHABLE as importingFolders } from './ImportingFolders.search';
import { SEARCHABLE as closingTheWindow } from './ClosingTheWindow.search';
import { SEARCHABLE as general } from './General.search';
import { SEARCHABLE as ledger } from './Ledger.search';
import { SEARCHABLE as linksOpenIn } from './LinksOpenIn.search';
import { SEARCHABLE as logs } from './Logs.search';
import { SEARCHABLE as recorder } from './Recorder.search';
import { SEARCHABLE as maintenance } from './Maintenance.search';
import { SEARCHABLE as namingTemplate } from './NamingTemplate.search';
import { SEARCHABLE as networkSharing } from './NetworkSharing.search';
import { SEARCHABLE as playback } from './Playback.search';
import { SEARCHABLE as privacy } from './Privacy.search';
import { SEARCHABLE as sites } from './Sites.search';
import { SEARCHABLE as profile } from './Profile.search';
import { SEARCHABLE as shortcuts } from './Shortcuts.search';
import { SEARCHABLE as stashBoxes } from './StashBoxes.search';
import { SEARCHABLE as storageFolders } from './StorageFolders.search';
import { SEARCHABLE as supportedSites } from './SupportedSites.search';
import { SEARCHABLE as tileMarks } from './TileMarksPicture.search';
import { SEARCHABLE as downloadTools } from './DownloadTools.search';
import { SEARCHABLE as importing } from './Importing.search';
import { SEARCHABLE as performance } from './Performance.search';
import { SEARCHABLE as scheduledTasks } from './ScheduledTasks.search';
import { SEARCHABLE as semantic } from './Semantic.search';
import { SEARCHABLE as updates } from './Updates.search';
import { SEARCHABLE as downloads } from './Downloads.search';
import { SEARCHABLE as swaps } from './Swaps.search';
import { SEARCHABLE as libraryFolders } from './Library.search';
import { SEARCHABLE as appearance } from './Appearance.search';
import { SEARCHABLE as documentation } from './Documentation.search';

export interface Searchable {
	name: string;
	section: string;
	show?: string;
	key?: string;
	help?: string;
	keywords?: string;
	page?: string;
	admin?: boolean;
}

export function everySection(): SettingsSection[] {
	return SETTINGS_GROUPS.flatMap((group) => group.sections);
}

export function fromRegistry(sections: SettingSection[]): Searchable[] {
	return sections.flatMap((section) =>
		(section.settings ?? [])
			.filter((entry: SettingEntry) => Boolean(entry.label))
			.map((entry: SettingEntry) => ({
				name: entry.label as string,
				section: REGISTRY_HOME[section.name] ?? section.name.toLowerCase(),
				key: entry.key,
				help: entry.help,
				keywords: (entry.choice_labels ?? []).join(' ') || undefined
			}))
	);
}

export function matching(index: Searchable[], typed: string): Searchable[] {
	const phrase = typed.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
	const byLead: Searchable[] = [];
	const byName: Searchable[] = [];
	const byKeyword: Searchable[] = [];
	const byHelp: Searchable[] = [];
	for (const entry of index) {
		const where = matchedIn(entry, typed);
		if (where === 'name' && entry.name.toLowerCase().startsWith(phrase)) byLead.push(entry);
		else if (where === 'name') byName.push(entry);
		else if (where === 'keyword') byKeyword.push(entry);
		else if (where === 'help') byHelp.push(entry);
	}
	return [...byLead, ...byName, ...byKeyword, ...byHelp];
}

type MatchedIn = 'name' | 'keyword' | 'help' | null;

export function matchedIn(entry: Searchable, typed: string): MatchedIn {
	const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
	if (words.length === 0) return null;

	const name = entry.name.toLowerCase();
	const keywords = (entry.keywords ?? '').toLowerCase();
	const help = (entry.help ?? '').toLowerCase();
	if (!words.every((word) => `${name} ${keywords} ${help}`.includes(word))) return null;
	if (words.every((word) => name.includes(word))) return 'name';
	if (words.every((word) => `${name} ${keywords}`.includes(word))) return 'keyword';
	return 'help';
}

export const DECLARED: Searchable[] = [
	...importing,
	...performance,
	...scheduledTasks,
	...semantic,
	...updates,
	...downloads,
	...swaps,
	...libraryFolders,
	...music,
	...getToKnow,
	...insights,
	...recognitionSwitches,
	...users,
	...backup,
	...editing,
	...faces,
	...watermarks,
	...graphicsCard,
	...importingFolders,
	...closingTheWindow,
	...general,
	...ledger,
	...linksOpenIn,
	...logs,
	...recorder,
	...maintenance,
	...namingTemplate,
	...networkSharing,
	...playback,
	...privacy,
	...sites,
	...profile,
	...shortcuts,
	...stashBoxes,
	...storageFolders,
	...supportedSites,
	...tileMarks,
	...downloadTools,
	...appearance,
	...documentation
];

export function indexOf(sections: SettingSection[], admin: boolean): Searchable[] {
	return [...fromRegistry(sections), ...DECLARED.filter((entry) => admin || !entry.admin)];
}

interface FoundSection {
	section: SettingsSection;
	entries: Searchable[];
}

export function grouped(
	index: Searchable[],
	sections: SettingsSection[],
	typed: string
): FoundSection[] {
	const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
	if (words.length === 0) return [];

	const crumbs = crumbsOf(typed);
	if (crumbs) {
		const landed = landing(index, sections, crumbs);
		return landed ? [{ section: landed.section, entries: landed.entry ? [landed.entry] : [] }] : [];
	}

	const known = new Map(sections.map((one) => [one.id, one]));
	const order: string[] = [];
	const under = new Map<string, Searchable[]>();

	function start(id: string): boolean {
		if (under.has(id)) return true;
		if (!known.has(id)) return false;
		order.push(id);
		under.set(id, []);
		return true;
	}

	for (const one of sections) {
		if (words.every((word) => one.label.toLowerCase().includes(word))) start(one.id);
	}

	const placed = new Set<string>();
	for (const entry of matching(index, typed)) {
		const address = resolveAddress(entry.section, entry.key, entry.show);
		const lands = address.section;
		const row = address.key === undefined ? undefined : `${lands}#${address.key}`;
		if (row !== undefined && placed.has(row)) continue;
		if (!start(lands)) continue;
		if (row !== undefined) placed.add(row);
		under.get(lands)?.push(entry);
	}

	return order.map((id) => ({
		section: known.get(id) as SettingsSection,
		entries: under.get(id) ?? []
	}));
}

export function landing(
	index: Searchable[],
	sections: SettingsSection[],
	crumbs: readonly string[]
): { section: SettingsSection; entry?: Searchable } | null {
	const said = (text: string) => text.trim().toLowerCase();
	const section = sections.find((one) => said(one.label) === said(crumbs[0] ?? ''));
	if (!section) return null;
	const here = index.filter(
		(entry) => resolveAddress(entry.section, entry.key, entry.show).section === section.id
	);
	const below = crumbs.slice(1);
	for (const crumb of [...below].reverse()) {
		const entry = here.find((one) => said(one.name) === said(crumb));
		if (entry) return { section, entry };
	}
	const wordsOf = (text: string) => said(text).split(/\s+/).filter(Boolean);
	for (let at = below.length - 1; at >= 0; at--) {
		const words = wordsOf(below[at]);
		const named = here.filter((one) => words.every((word) => said(one.name).includes(word)));
		if (named.length === 0) continue;
		const above = below.slice(0, at).flatMap(wordsOf);
		const told = (one: Searchable) =>
			said([one.name, one.keywords, one.help, one.key, one.page].filter(Boolean).join(' '));
		const chosen = named.find((one) => above.every((word) => told(one).includes(word)));
		return { section, entry: chosen ?? named[0] };
	}
	return { section };
}

export function firstMatch(groups: FoundSection[]): string | null {
	return groups[0]?.section.id ?? null;
}

export function firstResult(
	groups: FoundSection[],
	typed: string
): { section: string; key?: string; show?: string; name?: string } | null {
	const group = groups[0];
	if (!group) return null;
	const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
	const byName = words.every((word) => group.section.label.toLowerCase().includes(word));
	const entry = byName ? undefined : group.entries[0];
	if (!entry) return { section: group.section.id };
	return { section: entry.section, key: entry.key, show: entry.show, name: nameToFind(entry) };
}

export function nameToFind(entry: Searchable): string | undefined {
	return entry.key ? undefined : entry.name;
}
