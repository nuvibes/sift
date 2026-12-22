// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which programs do the downloading and which version of each is running: the words, and what
 * somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	name: 'Download tools',
	help: 'See which programs Sift downloads with, and the version of each one.',
	/** What each tool is for, keyed by the server's key so a tool added later still draws. */
	purpose: {
		ffmpeg: "Joins a video's picture and sound, and generates every preview.",
		'yt-dlp': 'Downloads videos from most Sites.',
		'gallery-dl': 'Downloads galleries of photos.',
		'js-runtime':
			"yt-dlp uses this engine to get through some Sites' checks. Without an engine, YouTube offers fewer formats."
	} as Record<string, string>,
	shipped: 'Shipped with Sift.',
	missing: 'Not found on the computer running Sift.',
	devicesOwn:
		"Sift didn't find its own copy, so it uses the one already on the computer running Sift.",
	engine: 'JavaScript engine',
	noneFound: 'None found',
	notResponding: 'Not responding',
	check: 'Check',
	checkLabel: 'Check for a newer yt-dlp',
	checkHelp:
		'See whether a newer yt-dlp is out, which is often what fixes downloads that stopped working.',
	checkMore: 'Sift only looks when you choose Check.',
	cannotAsk: "Couldn't check the tools.",
	checking: 'Checking\u2026',
	cannotCheck: "Couldn't check. Try again in a moment.",
	unreachable: "Couldn't reach yt-dlp's release list. Try again later.",
	/** When the proxy is what kept the list out, by the server's reason. */
	proxy: {
		proxy_unreachable:
			"Couldn't reach yt-dlp's release list, because the proxy the computer running Sift is set to use didn't answer. Check the proxy settings on the computer running Sift.",
		proxy_sign_in:
			"Couldn't reach yt-dlp's release list, because the proxy the computer running Sift is set to use asks for a sign-in. Write the name and password into the HTTPS_PROXY address, or ask whoever runs the network.",
		proxy_refused:
			"Couldn't reach yt-dlp's release list, because the proxy the computer running Sift is set to use didn't let the connection through. Check the proxy settings on the computer running Sift."
	},
	newer: (version: string) => `yt-dlp ${version} is out, and comes with the next Sift update.`,
	newest: (version: string) => `This is the newest yt-dlp (${version}).`
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		key: 'updates.download_tools',
		section: 'updates',
		admin: true,
		help: COPY.help,
		keywords:
			'yt-dlp ytdlp gallery-dl ffmpeg quickjs javascript engine version versions out of date outdated update newer check tools programs'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.checkLabel,
		key: 'updates.download_tools.yt-dlp',
		section: 'updates',
		admin: true,
		keywords: 'yt-dlp newer version update downloader tool check'
	}
];
