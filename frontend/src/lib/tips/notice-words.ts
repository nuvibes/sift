/* The words of the Notices: a badge, one sentence, one action. */
import { counted } from '$lib/entity/entity-counts';

export const NOTICE_WORDS = {
	newVersion: {
		badge: (version: string) => `Sift ${version}`,
		sentence: (version: string) => `Sift ${version} is available.`,
		action: "See what's new"
	},
	updated: {
		badge: (version: string) => `New in ${version}`,
		sentence: (version: string) =>
			`Sift was updated to ${version}. Read the release notes to see what's new.`,
		action: "See what's new",
		/** Where the pane has no notes of this version to lead to. */
		noNotes: {
			badge: (version: string) => `Sift ${version}`,
			sentence: (version: string) => `Sift was updated to ${version}.`,
			action: 'Open Updates and Info'
		}
	},
	modelsChanged: {
		badge: 'New models',
		sentence: 'Smart Search has new, more accurate models. Process your library again to use them.',
		action: 'Open Smart Search'
	},
	cookiesWaiting: {
		badge: 'Waiting for cookies',
		/** One Site by name, several by their count; Downloads lists them. */
		sentence: (sites: readonly string[]) =>
			sites.length === 1
				? `${sites[0]} needs cookies before its downloads can start.`
				: `${counted(sites.length)} Sites need cookies before their downloads can start.`,
		action: 'Open Downloads'
	}
} as const;
