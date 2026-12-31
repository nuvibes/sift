// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which programs do the downloading and which version of each is running: the words, and what
 * somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	name: 'Download tools',
	help: 'See the version of each program Sift uses to download files.',
	/** What each tool is for, keyed by the server's key so a tool added later still draws. */
	purpose: {
		ffmpeg: "Combines a video's picture and sound, and generates previews.",
		'yt-dlp': 'Downloads videos from most Sites.',
		'gallery-dl': 'Downloads photo galleries.',
		'js-runtime':
			'Helps yt-dlp download from Sites that check for bots. Without it, YouTube has fewer formats.'
	} as Record<string, string>,
	shipped: 'Included with Sift.',
	missing: 'Not found on the computer running Sift.',
	devicesOwn:
		"Sift couldn't find its own copy, so it's using the one installed on the computer running Sift.",
	engine: 'JavaScript engine',
	noneFound: 'None found',
	notResponding: 'Not responding',
	check: 'Check',
	checkLabel: 'Check for a newer yt-dlp',
	checkHelp:
		'Check for a new version of yt-dlp. Updating it often fixes downloads that stopped working.',
	checkMore: 'Sift only checks when you click Check.',
	cannotAsk: "Sift couldn't check the tools.",
	cannotCheck: "Sift couldn't check. Try again in a moment.",
	unreachable: "Sift couldn't connect to yt-dlp's release list. Try again later.",
	/** When the proxy is what kept the list out, by the server's reason. */
	proxy: {
		proxy_unreachable:
			"Sift couldn't connect to yt-dlp's release list because the proxy didn't respond. Check the proxy settings on the computer running Sift.",
		proxy_sign_in:
			"Sift couldn't connect to yt-dlp's release list because the proxy needs a sign-in. Add the username and password to the HTTPS_PROXY address, or ask whoever manages your network.",
		proxy_refused:
			"Sift couldn't connect to yt-dlp's release list because the proxy blocked it. Check the proxy settings on the computer running Sift."
	},
	newer: (version: string) =>
		`yt-dlp ${version} is available, and comes with the next Sift update.`,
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
