/* The words of the six Notices: a badge, one sentence, one action. */

export const NOTICE_WORDS = {
	newVersion: {
		badge: (version: string) => `Sift ${version}`,
		sentence: (version: string) => `Sift ${version} is available, with notes on what is new.`,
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
		sentence: 'Smart Search has new models: describe your library again to use them.',
		action: 'Open Smart Search'
	},
	cookiesWaiting: {
		badge: 'Waiting for cookies',
		sentence: 'A Site is waiting for cookies, and its downloads start once you add them.',
		action: 'Open Downloads'
	},
	swapNoTunnel: {
		badge: 'Needs a tunnel',
		sentence: 'A swap goes through one of your tunnels, and there are none yet.',
		action: 'Open Sites and Tunnels settings'
	}
} as const;
