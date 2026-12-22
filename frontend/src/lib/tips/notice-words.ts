/* The words of the six Notices: a badge, one sentence, one action. */
import { counted } from '$lib/entity/entity-counts';

export const NOTICE_WORDS = {
	newVersion: {
		badge: (version: string) => `Sift ${version}`,
		sentence: (version: string) =>
			`Sift ${version} is available. Read what's new, then update when you're ready.`,
		action: "See what's new"
	},
	updated: {
		badge: (version: string) => `New in ${version}`,
		sentence: (version: string) =>
			`Sift was updated to ${version}, and its notes say what changed.`,
		action: "See what's new"
	},
	modelsChanged: {
		badge: 'New models',
		sentence:
			'Smart Search has new, more accurate models. Describe your library again to use them.',
		action: 'Open Smart Search'
	},
	cookiesWaiting: {
		badge: 'Waiting for cookies',
		/** One Site by name, several by their count; Downloads lists them. */
		sentence: (sites: readonly string[]) =>
			sites.length === 1
				? `${sites[0]} needs your cookies before its downloads can start.`
				: `${counted(sites.length)} Sites need your cookies before their downloads can start.`,
		action: 'Open Downloads'
	},
	swapNoTunnel: {
		badge: 'Needs a tunnel',
		sentence: "A swap goes through a tunnel, and you haven't added a tunnel yet.",
		action: 'Open Sites and Tunnels settings'
	}
} as const;
